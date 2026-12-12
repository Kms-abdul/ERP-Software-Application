import os
import json
import uuid
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from flask import Blueprint, request, jsonify, current_app, send_file
from werkzeug.utils import secure_filename
from extensions import db, get_now, get_today, to_local_time
from sqlalchemy import inspect, text, or_
from sqlalchemy.orm import selectinload
from models import (
    RemittanceMaster, RemittanceDenomination, RemittanceReceipt,
    FeePayment, FeePaymentReversal, Branch, User, Student
)
from helpers import token_required, require_academic_year, has_global_branch_access
from services.sequence_service import SequenceService

remittance_bp = Blueprint('remittance_bp', __name__)

def ensure_remittance_columns():
    try:
        inspector = inspect(db.engine)
        columns = [col['name'] for col in inspector.get_columns('remittance_master')]
        if 'deposit_type' not in columns:
            db.session.execute(text("ALTER TABLE remittance_master ADD COLUMN deposit_type VARCHAR(50) NOT NULL DEFAULT 'Corporate Office'"))
        if 'bank_name' not in columns:
            db.session.execute(text("ALTER TABLE remittance_master ADD COLUMN bank_name VARCHAR(100) NULL"))
        if 'account_number' not in columns:
            db.session.execute(text("ALTER TABLE remittance_master ADD COLUMN account_number VARCHAR(100) NULL"))
        if 'reference_no' not in columns:
            db.session.execute(text("ALTER TABLE remittance_master ADD COLUMN reference_no VARCHAR(100) NULL"))
        if 'academic_year' not in columns:
            db.session.execute(text("ALTER TABLE remittance_master ADD COLUMN academic_year VARCHAR(20) NULL"))
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.warning(f"Note on ensure_remittance_columns: {e}")

ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg'}
ALLOWED_MIMETYPES = {'application/pdf', 'image/png', 'image/jpeg', 'image/pjpeg'}
MAX_ATTACHMENT_SIZE = 5 * 1024 * 1024  # 5 MB

def allowed_file(file_obj_or_filename):
    if hasattr(file_obj_or_filename, 'filename'):
        filename = file_obj_or_filename.filename
        mimetype = getattr(file_obj_or_filename, 'mimetype', None)
        if mimetype and mimetype.lower() not in ALLOWED_MIMETYPES:
            return False
    else:
        filename = str(file_obj_or_filename)
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_project_root():
    return os.path.abspath(os.path.join(current_app.root_path, '..'))

def get_remittance_media_base():
    return os.path.join(get_project_root(), 'Media', 'remittances')

def resolve_branch(branch_val):
    if not branch_val or branch_val == 'All' or branch_val == 'AllBranches':
        return None, None
    try:
        b_id = int(branch_val)
        branch_obj = Branch.query.get(b_id)
        return branch_obj.id if branch_obj else b_id, branch_obj.branch_name if branch_obj else str(b_id)
    except ValueError:
        branch_obj = Branch.query.filter_by(branch_name=branch_val).first()
        return (branch_obj.id, branch_obj.branch_name) if branch_obj else (None, branch_val)

def get_username_safe(user_id):
    if not user_id:
        return ""
    if str(user_id).isdigit():
        user = User.query.get(int(user_id))
        return user.username if user else str(user_id)
    return str(user_id)

def calculate_branch_cash_position(branch_id, branch_name, academic_year=None):
    """
    Calculates exact cash collection, remitted amount, and available cash in hand for a branch,
    harmonized with the Accounting Reconciliation Dashboard methodology across financial/academic years.
    """
    from sqlalchemy import or_, and_

    # Determine Academic Year Date Boundaries (Indian Financial Year: 01-Apr to 31-Mar)
    fy_start_year = None
    if academic_year and academic_year not in ('All', 'AllBranches', 'AllYears', ''):
        try:
            fy_start_year = int(str(academic_year).split("-")[0])
        except (ValueError, IndexError, AttributeError):
            fy_start_year = None

    today_date = get_today()
    today_str = today_date.strftime('%Y-%m-%d')

    has_reversals = inspect(db.engine).has_table("fee_payment_reversals")

    reversal_exists = (
        db.session.query(FeePaymentReversal.id)
        .filter(FeePaymentReversal.original_payment_id == FeePayment.id)
        .exists()
        if has_reversals
        else None
    )
    active_or_reversed_status = (
        or_(FeePayment.status == 'A', reversal_exists)
        if reversal_exists is not None
        else (FeePayment.status == 'A')
    )

    all_cash_reversals = []
    if has_reversals:
        rev_q = (
            FeePaymentReversal.query
            .join(FeePayment, FeePaymentReversal.original_payment_id == FeePayment.id)
            .filter(FeePayment.payment_mode.in_(['Cash', 'CASH', 'cash']))
        )
        if branch_name:
            rev_q = rev_q.filter(FeePayment.branch == branch_name)
        all_cash_reversals = rev_q.all()

    fy_opening_balance = Decimal(0)
    today_cancelled = Decimal(0)
    total_cash_cancelled = Decimal(0)

    if fy_start_year:
        start_date = date(fy_start_year, 4, 1)
        end_date = date(fy_start_year + 1, 3, 31)

        # 1. Opening Balance Brought Forward From Prior Financial Years (< start_date)
        # Matches Reconciliation Dashboard Opening Balance (Opening Debit - Opening Credit)
        prev_fee_q = FeePayment.query.filter(
            active_or_reversed_status,
            FeePayment.payment_mode.in_(['Cash', 'CASH', 'cash'])
        )
        if branch_name:
            prev_fee_q = prev_fee_q.filter(FeePayment.branch == branch_name)
        prev_fee_q = prev_fee_q.filter(
            or_(
                FeePayment.payment_date < start_date,
                and_(FeePayment.payment_date == None, FeePayment.academic_year < academic_year)
            )
        )
        prior_fee_payments = prev_fee_q.all()
        opening_debit = sum(Decimal(str(p.amount_paid or 0)) for p in prior_fee_payments)

        prev_rem_q = RemittanceMaster.query.filter(
            RemittanceMaster.is_active == True,
            RemittanceMaster.status.in_(['Approved', 'Pending']),
            RemittanceMaster.business_date < start_date
        )
        if branch_id:
            prev_rem_q = prev_rem_q.filter(RemittanceMaster.branch_id == branch_id)
        prior_remittances = prev_rem_q.all()
        opening_credit = sum(Decimal(str(r.deposit_amount or 0)) for r in prior_remittances)
        prior_cancelled = sum(
            Decimal(str(rv.reversed_amount_paid or 0))
            for rv in all_cash_reversals
            if rv.reversed_at and to_local_time(rv.reversed_at).date() < start_date
        )

        fy_opening_balance = (opening_debit - prior_cancelled) - opening_credit

        # 2. Current Academic Year Collections (start_date <= payment_date <= end_date)
        curr_fee_q = FeePayment.query.filter(
            active_or_reversed_status,
            FeePayment.payment_mode.in_(['Cash', 'CASH', 'cash'])
        )
        if branch_name:
            curr_fee_q = curr_fee_q.filter(FeePayment.branch == branch_name)
        curr_fee_q = curr_fee_q.filter(
            or_(
                and_(FeePayment.payment_date >= start_date, FeePayment.payment_date <= end_date),
                and_(FeePayment.payment_date == None, FeePayment.academic_year == academic_year)
            )
        )
        curr_fee_payments = curr_fee_q.all()
        ay_cash_collected = sum(Decimal(str(p.amount_paid or 0)) for p in curr_fee_payments)
        ay_cash_cancelled = sum(
            Decimal(str(rv.reversed_amount_paid or 0))
            for rv in all_cash_reversals
            if rv.reversed_at and start_date <= to_local_time(rv.reversed_at).date() <= end_date
        )
        total_cash_cancelled = ay_cash_cancelled

        # 3. Current Academic Year Remittances (start_date <= business_date <= end_date)
        curr_rem_q = RemittanceMaster.query.filter(
            RemittanceMaster.is_active == True,
            RemittanceMaster.status.in_(['Approved', 'Pending']),
            RemittanceMaster.business_date >= start_date,
            RemittanceMaster.business_date <= end_date
        )
        if branch_id:
            curr_rem_q = curr_rem_q.filter(RemittanceMaster.branch_id == branch_id)
        curr_remittances = curr_rem_q.all()
        ay_remitted = sum(Decimal(str(r.deposit_amount or 0)) for r in curr_remittances)

        # Total cumulative figures for this branch / AY
        total_cash_collected = fy_opening_balance + ay_cash_collected - ay_cash_cancelled
        total_remitted = ay_remitted
        cash_in_hand = total_cash_collected - total_remitted

        # Daily closing calculations (Today Collections vs Yesterday's Closing, accounting for today's cancellations)
        today_collection = Decimal(0)
        for p in curr_fee_payments:
            p_date = getattr(p, 'payment_date', None)
            if p_date:
                p_str = p_date.strftime('%Y-%m-%d') if hasattr(p_date, 'strftime') else str(p_date)
                if p_str == today_str:
                    today_collection += Decimal(str(p.amount_paid or 0))

        today_cancelled = (
            sum(
                Decimal(str(rv.reversed_amount_paid or 0))
                for rv in all_cash_reversals
                if rv.reversed_at and to_local_time(rv.reversed_at).date() == today_date
            )
            if start_date <= today_date <= end_date
            else Decimal(0)
        )

        today_remitted = Decimal(0)
        for r in curr_remittances:
            r_date = getattr(r, 'business_date', None)
            if r_date:
                r_str = r_date.strftime('%Y-%m-%d') if hasattr(r_date, 'strftime') else str(r_date)
                if r_str == today_str:
                    today_remitted += Decimal(str(r.deposit_amount or 0))

        opening_balance = cash_in_hand - today_collection + today_cancelled + today_remitted

        all_active_payments = prior_fee_payments + curr_fee_payments

    else:
        # Fallback / Global mode without academic year filter
        fee_query = FeePayment.query.filter(
            active_or_reversed_status,
            FeePayment.payment_mode.in_(['Cash', 'CASH', 'cash'])
        )
        if branch_name:
            fee_query = fee_query.filter(FeePayment.branch == branch_name)
        all_active_payments = fee_query.all()
        total_cash_cancelled = sum(Decimal(str(rv.reversed_amount_paid or 0)) for rv in all_cash_reversals)
        total_cash_collected = sum(Decimal(str(p.amount_paid or 0)) for p in all_active_payments) - total_cash_cancelled

        rem_query = RemittanceMaster.query.filter(
            RemittanceMaster.is_active == True,
            RemittanceMaster.status.in_(['Approved', 'Pending'])
        )
        if branch_id:
            rem_query = rem_query.filter(RemittanceMaster.branch_id == branch_id)
        all_remittances = rem_query.all()
        total_remitted = sum(Decimal(str(r.deposit_amount or 0)) for r in all_remittances)

        cash_in_hand = total_cash_collected - total_remitted

        today_collection = Decimal(0)
        for p in all_active_payments:
            amt = Decimal(str(p.amount_paid or 0))
            p_date = getattr(p, 'payment_date', '') or ''
            p_date_str = p_date.strftime('%Y-%m-%d') if hasattr(p_date, 'strftime') else str(p_date)
            if p_date_str == today_str or p_date_str == '':
                today_collection += amt

        today_cancelled = (
            sum(
                Decimal(str(rv.reversed_amount_paid or 0))
                for rv in all_cash_reversals
                if rv.reversed_at and to_local_time(rv.reversed_at).date() == today_date
            )
            if start_date <= today_date <= end_date
            else Decimal(0)
        )

        today_remitted = Decimal(0)
        for r in all_remittances:
            r_amt = Decimal(str(r.deposit_amount or 0))
            r_date = getattr(r, 'business_date', '') or ''
            r_date_str = r_date.strftime('%Y-%m-%d') if hasattr(r_date, 'strftime') else str(r_date)
            if r_date_str == today_str or r_date_str == '':
                today_remitted += r_amt

        opening_balance = cash_in_hand - today_collection + today_cancelled + today_remitted

    # 3. Find unremitted active cash receipts (supporting partial remittances; cancelled receipts stay excluded)
    remitted_rows = db.session.query(RemittanceReceipt.fee_receipt_id, RemittanceReceipt.receipt_amount).join(
        RemittanceMaster, RemittanceReceipt.remittance_id == RemittanceMaster.id
    ).filter(
        RemittanceMaster.is_active == True,
        RemittanceMaster.status.in_(['Approved', 'Pending'])
    ).all()

    remitted_totals = {}
    for r_id, r_amt in remitted_rows:
        remitted_totals[r_id] = remitted_totals.get(r_id, Decimal(0)) + Decimal(str(r_amt or 0))

    receipts_data = []
    # Sort chronologically by payment date and id for FIFO allocation
    active_only_payments = [p for p in all_active_payments if getattr(p, "status", "A") == "A"]
    sorted_payments = sorted(active_only_payments, key=lambda x: (str(getattr(x, 'payment_date', '') or ''), x.id))
    for p in sorted_payments:
        orig_amount = Decimal(str(p.amount_paid or 0))
        remitted_amt = remitted_totals.get(p.id, Decimal(0))
        unremitted_amt = orig_amount - remitted_amt
        if unremitted_amt > Decimal(0):
            student_name = "Unknown"
            if p.student:
                student_name = f"{p.student.first_name or ''} {p.student.last_name or ''}".strip()
            receipts_data.append({
                "payment_id": p.id,
                "receipt_no": p.receipt_no,
                "student_name": student_name or str(p.student_id),
                "class_name": p.class_name,
                "payment_mode": p.payment_mode,
                "payment_date": p.payment_date.strftime("%Y-%m-%d") if getattr(p, "payment_date", None) and hasattr(p.payment_date, "strftime") else str(getattr(p, "payment_date", "") or ""),
                "amount": float(unremitted_amt)
            })

    return {
        "cash_in_hand": float(cash_in_hand),
        "opening_balance": float(opening_balance),
        "fy_opening_balance": float(fy_opening_balance) if fy_start_year else 0.0,
        "today_collection": float(today_collection),
        "today_cancelled": float(today_cancelled),
        "today_remitted": float(today_remitted),
        "total_cash_collected": float(total_cash_collected),
        "total_cash_cancelled": float(total_cash_cancelled),
        "total_remitted": float(total_remitted),
        "unremitted_receipts": receipts_data
    }

@remittance_bp.route('/cash-position', methods=['GET'])
@token_required
def get_cash_position(current_user):
    """
    Returns real-time read-only cash position and unremitted cash receipts for cashier closing.
    """
    try:
        ensure_remittance_columns()
        branch_val = request.args.get('branch_id') or request.args.get('branch') or request.headers.get('X-Branch') or current_user.branch
        if not has_global_branch_access(current_user):
            branch_val = current_user.branch
            
        branch_id, branch_name = resolve_branch(branch_val)
        if not branch_id and not branch_name:
            return jsonify({"error": "A specific Branch is required to calculate Cash in Hand"}), 400
            
        h_year, err, code = require_academic_year()
        if err: return err, code
        
        position_data = calculate_branch_cash_position(branch_id, branch_name, h_year)
        position_data["branch_id"] = branch_id
        position_data["branch_name"] = branch_name
        
        return jsonify(position_data), 200
    except Exception:
        current_app.logger.exception("Error getting cash position")
        return jsonify({"error": "Could not retrieve cash position. Contact the administrator."}), 500

@remittance_bp.route('', methods=['POST'])
@token_required
def create_remittance(current_user):
    """
    Record a cash remittance deposit to Corporate Office with denomination verification.
    """
    attachment_rel_path = None
    try:
        ensure_remittance_columns()
        is_multipart = request.content_type and request.content_type.startswith('multipart/form-data')
        if is_multipart:
            data = request.form
        else:
            data = request.json or {}
            
        branch_val = data.get('branch_id') or request.headers.get('X-Branch') or current_user.branch
        if not has_global_branch_access(current_user):
            branch_val = current_user.branch
            
        branch_id, branch_name = resolve_branch(branch_val)
        if not branch_id:
            return jsonify({"error": "Valid branch_id is required"}), 400
            
        business_date_str = data.get('business_date', get_today().strftime('%Y-%m-%d'))
        try:
            business_date = datetime.strptime(business_date_str, '%Y-%m-%d').date()
        except ValueError:
            return jsonify({"error": "Invalid business_date format. Use YYYY-MM-DD"}), 400
            
        try:
            deposit_amount = Decimal(str(data.get('deposit_amount', 0)))
        except (ValueError, TypeError, InvalidOperation):
            return jsonify({"error": "Invalid deposit_amount value"}), 400
            
        if deposit_amount <= Decimal(0):
            return jsonify({"error": "Deposit amount must be greater than zero"}), 400
            
        h_year, err, code = require_academic_year()
        if err: return err, code
        
        # Serialize per branch for the duration of the transaction to prevent concurrent overdrafts
        db.session.query(Branch).with_for_update().filter_by(id=branch_id).first()
        
        position = calculate_branch_cash_position(branch_id, branch_name, h_year)
        system_cash_in_hand = Decimal(str(position["cash_in_hand"]))
        
        if deposit_amount > system_cash_in_hand:
            return jsonify({
                "error": f"Fraud Prevention Check Failed: Deposit amount (₹{deposit_amount:,.2f}) exceeds currently available system Cash in Hand (₹{system_cash_in_hand:,.2f})."
            }), 400
            
        remaining_cash = system_cash_in_hand - deposit_amount
        
        # Denomination validation
        raw_denoms = data.get('denominations', '[]')
        if isinstance(raw_denoms, str):
            try:
                denoms = json.loads(raw_denoms)
            except json.JSONDecodeError:
                return jsonify({"error": "Invalid JSON format in denominations"}), 400
        else:
            denoms = raw_denoms
            
        if not isinstance(denoms, list):
            return jsonify({"error": "Denominations must be a list"}), 400
            
        if denoms:
            denom_total = Decimal(0)
            for d in denoms:
                if not isinstance(d, dict):
                    return jsonify({"error": "Each denomination entry must be an object"}), 400
                try:
                    val = Decimal(str(d.get('denomination', 0)))
                    qty = int(d.get('quantity', 0))
                except (ValueError, TypeError, InvalidOperation):
                    return jsonify({"error": "Invalid denomination or quantity value"}), 400
                if val <= 0 or qty < 0:
                    return jsonify({"error": "Denomination must be positive and quantity must not be negative"}), 400
                denom_total += val * qty
            if abs(denom_total - deposit_amount) > Decimal('0.01'):
                return jsonify({
                    "error": f"Denomination mismatch: Sum of denominations (₹{denom_total:,.2f}) does not equal Deposit Amount (₹{deposit_amount:,.2f})."
                }), 400
                
        # File Attachment validation and storage prep
        pending_file_save = None
        if is_multipart and 'attachment' in request.files:
            file = request.files['attachment']
            if file and file.filename != '':
                if not allowed_file(file):
                    return jsonify({"error": "Invalid attachment format or content type. Only PDF, PNG, and JPEG are allowed."}), 400
                
                file.seek(0, os.SEEK_END)
                file_size = file.tell()
                file.seek(0)
                if file_size > MAX_ATTACHMENT_SIZE:
                    return jsonify({"error": "Attachment size exceeds maximum allowed limit of 5 MB."}), 400
                
                branch_dir = os.path.join(get_remittance_media_base(), str(branch_id))
                os.makedirs(branch_dir, exist_ok=True)
                orig_ext = file.filename.rsplit('.', 1)[1].lower()
                ts = get_now().strftime('%Y%m%d%H%M%S')
                uid = str(uuid.uuid4().hex)[:6]
                new_fname = f"SLIP_{ts}_{uid}.{orig_ext}"
                full_path = os.path.join(branch_dir, new_fname)
                attachment_rel_path = os.path.relpath(full_path, get_project_root())
                pending_file_save = (file, full_path)
                
        # Generate Remittance Number
        ay_id = SequenceService.resolve_academic_year_id(h_year) or 1
        remittance_no = SequenceService.generate_remittance_number(branch_id, ay_id)
        
        deposit_type = data.get('deposit_type') or 'Corporate Office'
        bank_name = data.get('bank_name') or None
        account_number = data.get('account_number') or None
        reference_no = data.get('reference_no') or None

        remittance = RemittanceMaster(
            remittance_no=remittance_no,
            branch_id=branch_id,
            business_date=business_date,
            academic_year=h_year,
            deposit_type=deposit_type,
            bank_name=bank_name,
            account_number=account_number,
            reference_no=reference_no,
            cash_in_hand=system_cash_in_hand,
            deposit_amount=deposit_amount,
            remaining_cash=remaining_cash,
            attachment_path=attachment_rel_path,
            status='Pending',
            remarks=data.get('remarks', ''),
            created_by=current_user.user_id,
            updated_by=current_user.user_id,
            is_active=True
        )
        db.session.add(remittance)
        db.session.flush()
        
        # Save Denominations
        for d in denoms:
            try:
                val = int(Decimal(str(d.get('denomination', 0))))
                qty = int(d.get('quantity', 0))
            except (ValueError, TypeError, InvalidOperation):
                continue
            if qty > 0 and val > 0:
                d_row = RemittanceDenomination(
                    remittance_id=remittance.id,
                    denomination=val,
                    quantity=qty,
                    amount=Decimal(str(val)) * Decimal(str(qty)),
                    created_by=current_user.user_id,
                    updated_by=current_user.user_id
                )
                db.session.add(d_row)
                
        # Save Receipts: Derive associations automatically on the server via FIFO allocation against deposit amount
        amount_to_allocate = deposit_amount
        for rec in position.get("unremitted_receipts", []):
            if amount_to_allocate <= Decimal(0):
                break
            rec_id = rec.get("payment_id")
            avail_amount = Decimal(str(rec.get("amount", 0)))
            if avail_amount <= Decimal(0) or not rec_id:
                continue
                
            alloc_amount = min(amount_to_allocate, avail_amount)
            r_row = RemittanceReceipt(
                remittance_id=remittance.id,
                fee_receipt_id=int(rec_id),
                receipt_amount=alloc_amount,
                created_by=current_user.user_id,
                updated_by=current_user.user_id
            )
            db.session.add(r_row)
            amount_to_allocate -= alloc_amount
                
        if pending_file_save:
            file_obj, path_to_save = pending_file_save
            file_obj.save(path_to_save)
            
        db.session.commit()
        
        denoms_out = [{
            "denomination": d.denomination,
            "quantity": d.quantity,
            "amount": float(d.amount)
        } for d in remittance.denominations]

        return jsonify({
            "message": f"Remittance deposit ({deposit_type}) submitted successfully and pending Head Office approval.",
            "remittance_id": remittance.id,
            "remittance_no": remittance.remittance_no,
            "cash_in_hand": float(remittance.cash_in_hand),
            "deposit_amount": float(remittance.deposit_amount),
            "remaining_cash": float(remittance.remaining_cash),
            "status": remittance.status,
            "remittance": {
                "id": remittance.id,
                "remittance_no": remittance.remittance_no,
                "branch_id": branch_id,
                "branch_name": branch_name,
                "business_date": business_date.strftime('%Y-%m-%d'),
                "deposit_type": deposit_type,
                "bank_name": bank_name or "",
                "account_number": account_number or "",
                "reference_no": reference_no or "",
                "cash_in_hand": float(remittance.cash_in_hand),
                "deposit_amount": float(remittance.deposit_amount),
                "remaining_cash": float(remittance.remaining_cash),
                "status": remittance.status,
                "remarks": remittance.remarks or "",
                "created_by": get_username_safe(current_user.user_id),
                "created_at": get_now().strftime('%Y-%m-%d %H:%M:%S'),
                "denominations": denoms_out
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        if attachment_rel_path:
            try:
                os.remove(os.path.join(get_project_root(), attachment_rel_path))
            except Exception:
                pass
        current_app.logger.exception("Error creating remittance")
        # TEMPORARY DEBUG: remove after diagnosis (exposes internal details)
        return jsonify({
            "error": f"Could not create the remittance. [DEBUG] {type(e).__name__}: {str(e)[:500]}"
        }), 500

@remittance_bp.route('', methods=['GET'])
@token_required
def list_remittances(current_user):
    """
    List cash remittances with filters for status, date, and branch.
    """
    try:
        ensure_remittance_columns()
        query = RemittanceMaster.query.filter_by(is_active=True)
        
        branch_val = request.args.get('branch_id') or request.headers.get('X-Branch')
        if not has_global_branch_access(current_user):
            branch_val = current_user.branch
        if branch_val and branch_val not in ('All', 'AllBranches'):
            branch_id, _ = resolve_branch(branch_val)
            if branch_id:
                query = query.filter(RemittanceMaster.branch_id == branch_id)
                
        status_val = request.args.get('status', 'All')
        if status_val and status_val != 'All':
            query = query.filter(RemittanceMaster.status == status_val)
            
        start_date = request.args.get('start_date')
        if start_date:
            try:
                sd = datetime.strptime(start_date, '%Y-%m-%d').date()
                query = query.filter(RemittanceMaster.business_date >= sd)
            except ValueError:
                pass
                
        end_date = request.args.get('end_date')
        if end_date:
            try:
                ed = datetime.strptime(end_date, '%Y-%m-%d').date()
                query = query.filter(RemittanceMaster.business_date <= ed)
            except ValueError:
                pass
                
        remittances = query.order_by(RemittanceMaster.business_date.desc(), RemittanceMaster.id.desc()).all()

        reversals_by_pid = {}
        if inspect(db.engine).has_table("fee_payment_reversals"):
            linked_pids = [
                rc.fee_receipt_id
                for r in remittances
                for rc in r.receipts
                if rc.fee_receipt_id
            ]
            if linked_pids:
                for rv in FeePaymentReversal.query.filter(
                    FeePaymentReversal.original_payment_id.in_(linked_pids)
                ).all():
                    reversals_by_pid[rv.original_payment_id] = rv
        
        result = []
        for r in remittances:
            denoms = [{
                "denomination": d.denomination,
                "quantity": d.quantity,
                "amount": float(d.amount)
            } for d in r.denominations]
            
            receipts = []
            cancelled_linked_amount = 0.0
            for rc in r.receipts:
                fp = rc.fee_payment
                st = fp.status if fp else "A"
                rv = reversals_by_pid.get(rc.fee_receipt_id)
                amt_f = float(rc.receipt_amount)
                if st == "I":
                    cancelled_linked_amount += amt_f
                receipts.append({
                    "fee_receipt_id": rc.fee_receipt_id,
                    "receipt_no": fp.receipt_no if fp else str(rc.fee_receipt_id),
                    "amount": amt_f,
                    "status": st,
                    "cancel_reason": (rv.reason if rv else (fp.cancel_reason if fp else None)),
                    "cancelled_at": (
                        to_local_time(rv.reversed_at).strftime('%Y-%m-%d %H:%M')
                        if rv and rv.reversed_at
                        else None
                    ),
                })
            
            result.append({
                "id": r.id,
                "remittance_no": r.remittance_no,
                "branch_id": r.branch_id,
                "branch_name": r.branch.branch_name if r.branch else str(r.branch_id),
                "business_date": r.business_date.strftime('%Y-%m-%d') if r.business_date else "",
                "deposit_type": getattr(r, "deposit_type", "Corporate Office") or "Corporate Office",
                "bank_name": getattr(r, "bank_name", "") or "",
                "account_number": getattr(r, "account_number", "") or "",
                "reference_no": getattr(r, "reference_no", "") or "",
                "cash_in_hand": float(r.cash_in_hand),
                "deposit_amount": float(r.deposit_amount),
                "remaining_cash": float(r.remaining_cash),
                "attachment_path": r.attachment_path,
                "status": r.status,
                "remarks": r.remarks or "",
                "created_by": get_username_safe(r.created_by),
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                "approved_by": get_username_safe(r.approved_by),
                "approved_at": r.approved_at.strftime('%Y-%m-%d %H:%M:%S') if r.approved_at else "",
                "denominations": denoms,
                "receipts": receipts,
                "cancelled_linked_amount": round(cancelled_linked_amount, 2),
                "has_cancelled_receipts": cancelled_linked_amount > 0,
            })
            
        return jsonify(result), 200
    except Exception:
        current_app.logger.exception("Error listing remittances")
        return jsonify({"error": "Could not retrieve remittances. Contact the administrator."}), 500

@remittance_bp.route('/<int:remittance_id>/status', methods=['PATCH', 'POST'])
@token_required
def update_remittance_status(current_user, remittance_id):
    """
    Head Office admin review: Approve or Reject a remittance deposit.
    Acquires locks strictly in global Rank 1 (Branch) -> Rank 2 (RemittanceMaster) order.
    """
    try:
        from services.fee_transaction_service import FeeTransactionError, run_in_locked_transaction

        if getattr(current_user, "role", None) not in ("Admin", "Director"):
            return jsonify({"error": "Unauthorized: only Admin or Director can approve or reject remittances."}), 403

        data = request.json or {}
        new_status = data.get('status')
        if new_status not in ('Approved', 'Rejected'):
            return jsonify({"error": "Status must be Approved or Rejected"}), 400

        actor_id = getattr(current_user, "user_id", None)

        def _tx():
            remit_peek = db.session.get(RemittanceMaster, remittance_id)
            if not remit_peek or not remit_peek.is_active:
                raise FeeTransactionError("Remittance record not found", 404, "REMITTANCE_NOT_FOUND")

            # Rank 1: Branch FOR UPDATE
            db.session.query(Branch).with_for_update().filter_by(id=remit_peek.branch_id).first()

            # Rank 2: RemittanceMaster FOR UPDATE (populate_existing refreshes status from DB)
            remittance = (
                db.session.query(RemittanceMaster)
                .populate_existing()
                .with_for_update()
                .filter_by(id=remittance_id)
                .first()
            )
            if not remittance or not remittance.is_active:
                raise FeeTransactionError("Remittance record not found", 404, "REMITTANCE_NOT_FOUND")

            if remittance.status != 'Pending':
                if new_status == remittance.status:
                    return {
                        "message": f"Remittance is already {remittance.status}",
                        "id": remittance.id,
                        "status": remittance.status,
                    }
                raise FeeTransactionError(
                    f"Remittance is already {remittance.status} and cannot be changed to {new_status}.",
                    status_code=409,
                    error_code="REMITTANCE_ALREADY_FINALIZED",
                )

            remittance.status = new_status
            if 'remarks' in data and data['remarks']:
                remittance.remarks = data['remarks']
            remittance.approved_by = actor_id
            remittance.approved_at = get_now()
            remittance.updated_by = actor_id

            return {
                "message": f"Remittance {remittance.remittance_no} marked as {new_status} successfully.",
                "id": remittance.id,
                "status": remittance.status,
            }

        payload = run_in_locked_transaction(_tx)
        return jsonify(payload), 200
    except FeeTransactionError as exc:
        return jsonify(exc.to_dict()), exc.status_code
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Error updating remittance status")
        return jsonify({"error": "Could not update remittance status. Contact the administrator."}), 500

@remittance_bp.route('/<int:remittance_id>/attachment', methods=['GET'])
@token_required
def get_remittance_attachment(current_user, remittance_id):
    """
    Serve the uploaded deposit slip image/PDF for audit review.
    """
    try:
        remittance = RemittanceMaster.query.get(remittance_id)
        if not remittance or not remittance.attachment_path:
            return jsonify({"error": "No attachment found for this remittance"}), 404
            
        file_full_path = os.path.join(get_project_root(), remittance.attachment_path)
        if not os.path.exists(file_full_path):
            return jsonify({"error": "Attachment file not found on server storage"}), 404
            
        return send_file(file_full_path)
    except Exception:
        current_app.logger.exception("Error serving remittance attachment")
        return jsonify({"error": "Could not serve remittance attachment. Contact the administrator."}), 500
