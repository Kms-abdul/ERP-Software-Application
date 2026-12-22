from datetime import datetime, date
from extensions import db, get_now
from decimal import Decimal
from sqlalchemy import or_, event, select
from sqlalchemy.orm import declared_attr
from sqlalchemy import inspect

# pyrefly: ignore [missing-import]
from flask import g, has_request_context, request


class ImmutableLedgerError(Exception):
    """Raised when code attempts to mutate or delete immutable posted ledger records."""
    pass



class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True)

    table_name = db.Column(db.String(100), nullable=False)
    record_id = db.Column(db.String(100), nullable=True)

    module = db.Column(db.String(50), nullable=True)

    action = db.Column(db.String(20), nullable=False)

    old_data = db.Column(db.JSON, nullable=True)
    new_data = db.Column(db.JSON, nullable=True)

    user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=True)
    ip_address = db.Column(db.String(50), nullable=True)

    timestamp = db.Column(db.DateTime, nullable=False)

    __table_args__ = (
        db.Index("idx_audit_table_record", "table_name", "record_id"),
        db.Index("idx_audit_user", "user_id"),
        db.Index("idx_audit_timestamp", "timestamp"),
    )

    def __init__(
        self,
        table_name=None,
        record_id=None,
        module=None,
        action=None,
        old_data=None,
        new_data=None,
        user_id=None,
        ip_address=None,
        timestamp=None,
        **kwargs
    ):
        self.table_name = table_name
        self.record_id = record_id
        self.module = module
        self.action = action
        self.old_data = old_data
        self.new_data = new_data
        self.user_id = user_id
        self.ip_address = ip_address
        self.timestamp = timestamp
        for k, v in kwargs.items():
            setattr(self, k, v)
    
class AuditMixin(object):
    """
    Mixin to add created_at, updated_at, created_by, updated_by to all tables.
    """
    __audit_module__ = "GENERAL"
    created_at = db.Column(db.DateTime, default=get_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=get_now, onupdate=get_now, nullable=False)

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)

    @declared_attr
    def created_by(cls):
        return db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=True)

    @declared_attr
    def updated_by(cls):
        return db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=True)

class ClassMaster(db.Model, AuditMixin):
    __tablename__ = "classes"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    class_name = db.Column(db.String(50), unique=True, nullable=False)
    location = db.Column(db.String(50), default="Hyderabad")
    branch = db.Column(db.String(50), default="All")


class ClassSection(db.Model, AuditMixin):
    __tablename__ = "class_sections"
    __audit_module__ = "ACADEMICS"

    id = db.Column(db.Integer, primary_key=True)

    # FK to ClassMaster
    class_id = db.Column(
        db.Integer,
        db.ForeignKey("classes.id", ondelete="RESTRICT"),
        nullable=False
    )

    # FK to Branch
    branch_id = db.Column(
        db.Integer,
        db.ForeignKey("branches.id", ondelete="RESTRICT"),
        nullable=False
    )

    academic_year = db.Column(db.String(20), nullable=False)

    section_name = db.Column(db.String(10), nullable=False)

    student_strength = db.Column(db.Integer, nullable=False)

    is_active = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.UniqueConstraint(
            "class_id",
            "branch_id",
            "academic_year",
            "section_name",
            name="uq_class_branch_year_section"
        ),
        # Indexes for frequent lookup
        db.Index("idx_class_section_branch_year", "branch_id", "academic_year"),
        db.Index("idx_class_section_class", "class_id"),
    )



class User(db.Model, AuditMixin):
    __tablename__ = "users"
    __audit_module__ = "SYSTEM"
    user_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="Admin")
    useremail = db.Column(db.String(100), unique=True, nullable=True)
    branch = db.Column(db.String(50), default="AllBranches")
    location = db.Column(db.String(50), default="Hyderabad")


class PasswordResetOTP(db.Model, AuditMixin):
    __tablename__ = "password_reset_otps"
    __audit_module__ = "SYSTEM"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=False)
    otp_hash = db.Column(db.String(64), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, nullable=False, default=False)
    attempts = db.Column(db.Integer, default=0)
    
    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('reset_otps', lazy=True))


class Student(db.Model, AuditMixin):
    __tablename__ = "students"
    __audit_module__ = "STUDENT"
    student_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    
    # Basic Information
    admission_no = db.Column(db.String(50), unique=True)
    first_name = db.Column(db.String(100))
    StudentMiddleName = db.Column(db.String(100))
    last_name = db.Column(db.String(100))
    gender = db.Column(db.String(10))
    dob = db.Column(db.Date)
    Doa = db.Column(db.Date)
    BloodGroup = db.Column(db.String(10))
    Adharcardno = db.Column(db.String(50))
    Religion = db.Column(db.String(50))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(100))
    address = db.Column(db.Text)
    Category = db.Column(db.String(50))
    clazz = db.Column("class", db.String(20))
    section = db.Column(db.String(20))
    Roll_Number = db.Column(db.Integer)
    admission_date = db.Column(db.Date)
    status = db.Column(db.Enum("Active", "Inactive"), default="Active")
    MotherTongue = db.Column(db.String(50))
    Caste = db.Column(db.String(50))
    StudentType = db.Column(db.String(50))
    House = db.Column(db.String(50))
    photopath = db.Column(db.String(255))
    
    # Father Information
    Fatherfirstname = db.Column(db.String(100))
    FatherMiddleName = db.Column(db.String(100))
    FatherLastName = db.Column(db.String(100))
    FatherPhone = db.Column(db.String(20))
    SmsNo = db.Column(db.String(20))
    FatherEmail = db.Column(db.String(100))
    PrimaryQualification = db.Column(db.String(100))
    FatherOccuption = db.Column(db.String(100))
    FatherCompany = db.Column(db.String(100))
    FatherDesignation = db.Column(db.String(100))
    FatherAadhar = db.Column(db.String(50))
    FatherOrganizationId = db.Column(db.String(100))
    FatherOtherOrganization = db.Column(db.String(100))
    
    # Mother Information
    Motherfirstname = db.Column(db.String(100))
    MothermiddleName = db.Column(db.String(100))
    Motherlastname = db.Column(db.String(100))
    SecondaryPhone = db.Column(db.String(20))
    SecondaryEmail = db.Column(db.String(100))
    SecondaryQualification = db.Column(db.String(100))
    SecondaryOccupation = db.Column(db.String(100))
    SecondaryCompany = db.Column(db.String(100))
    SecondaryDesignation = db.Column(db.String(100))
    MotherAadhar = db.Column(db.String(50))
    MotherOrganizationId = db.Column(db.String(100))
    MotherOtherOrganization = db.Column(db.String(100))
    
    # Guardian Information
    GuardianName = db.Column(db.String(100))
    GuardianRelation = db.Column(db.String(50))
    GuardianQualification = db.Column(db.String(100))
    GuardianOccupation = db.Column(db.String(100))
    GuardianDesignation = db.Column(db.String(100))
    GuardianDepartment = db.Column(db.String(100))
    GuardianOfficeAddress = db.Column(db.Text)
    GuardianContactNo = db.Column(db.String(20))
    
    # Previous School Information
    SchoolName = db.Column(db.String(100))
    AdmissionNumber = db.Column(db.String(100))
    TCNumber = db.Column(db.String(20))
    PreviousSchoolClass = db.Column(db.String(15))
   
    
    # Additional Information
    AdmissionCategory = db.Column(db.String(50))
    AdmissionClass = db.Column(db.String(20))
    StudentHeight = db.Column(db.Numeric(5, 2))
    StudentWeight = db.Column(db.Numeric(5, 2))
    SamagraId = db.Column(db.String(50))
    ChildId = db.Column(db.String(50))
    PEN = db.Column(db.String(50))
    permanentCity = db.Column(db.String(100))
    previousSchoolName = db.Column(db.String(200))
    primaryIncomePerYear = db.Column(db.Numeric(12, 2))
    secondaryIncomePerYear = db.Column(db.Numeric(12, 2))
    primaryOfficeAddress = db.Column(db.Text)
    secondaryOfficeAddress = db.Column(db.Text)
    Hobbies = db.Column(db.Text)
    SecondLanguage = db.Column(db.String(50))
    ThirdLanguage = db.Column(db.String(50))
    GroupUniqueId = db.Column(db.String(50))
    serviceNumber = db.Column(db.String(50))
    EmploymentservingStatus = db.Column(db.String(50))
    inactivated_date = db.Column(db.DateTime, nullable=True)
    inactivate_reason = db.Column(db.String(255), nullable=True)
    inactivated_by = db.Column(db.Integer, nullable=True)
    ApaarId = db.Column(db.String(50))
    Stream = db.Column(db.String(50))
    EmploymentCategory = db.Column(db.String(50))
    
    # Branch and Year Segregation
    location = db.Column(db.String(50), default="Hyderabad")
    branch = db.Column(db.String(50))
    academic_year = db.Column(db.String(20))

    __table_args__ = (
        db.Index('idx_student_occupancy', 'class', 'section', 'branch', 'academic_year'),
    )


class FeeType(db.Model, AuditMixin):
    __tablename__ = "feetypes"
    __audit_module__ = "FEES"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    feetype = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(50))
    feetypegroup = db.Column(db.String(50))
    type = db.Column(db.String(50), default="Installment")
    displayname = db.Column(db.String(100))
    isrefundable = db.Column(db.Boolean, default=False)
    description = db.Column(db.String(255))
    
    # Branch and Year Segregation
    branch = db.Column(db.String(50))
    location = db.Column(db.String(50), default="Hyderabad")
    academic_year = db.Column(db.String(20))


class StudentFee(db.Model, AuditMixin):
    __tablename__ = "studentfees"
    __audit_module__ = "FEES"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"))
    fee_id = db.Column(db.Integer, nullable=True)  # Added to match DB schema
    fee_type_id = db.Column(db.Integer, db.ForeignKey("feetypes.id"))
    academic_year = db.Column(db.String(20))
    month = db.Column(db.String(20))
    monthly_amount = db.Column(db.Numeric(10, 2)) # Added to match DB schema
    total_fee = db.Column(db.Numeric(10, 2))
    paid_amount = db.Column(db.Numeric(10, 2), default=0)
    due_amount = db.Column(db.Numeric(10, 2), default=0)
    concession = db.Column(db.Numeric(10, 2), default=0)
    status = db.Column(db.Enum("Pending", "Partial", "Paid"), default="Pending")
    due_date = db.Column(db.Date, nullable=True)  # Added to match DB schema
    is_active = db.Column(db.Boolean, nullable=False, default= True)
    deleted_at = db.Column(db.DateTime, nullable = True)
    deleted_by = db.Column(db.Integer,nullable = True)
    fee_type = db.relationship("FeeType")
    student = db.relationship("Student")


class ClassFeeStructure(db.Model, AuditMixin):
    __tablename__ = "classfeestructure"
    __audit_module__ = "FEES"
    id = db.Column(db.Integer, primary_key=True)
    clazz = db.Column("class", db.String(50))
    feetypeid = db.Column(db.Integer, db.ForeignKey("feetypes.id"))
    academicyear = db.Column(db.String(20))
    totalamount = db.Column(db.Numeric(10, 2))
    monthly_amount = db.Column(db.Numeric(10, 2))
    installments_count = db.Column(db.Integer, default=0)
    isnewadmission = db.Column(db.Boolean, default=False)
    feegroup = db.Column(db.String(50))
    feetype = db.relationship("FeeType")

    # Branch and Year Segregation
    branch = db.Column(db.String(50))
    location = db.Column(db.String(50), default="Hyderabad")
    academic_year = db.Column(db.String(20))


class Concession(db.Model, AuditMixin):
    __tablename__ = "concessions"
    __audit_module__ = "FEES"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100)) # e.g., "Sibling Discount"
    description = db.Column(db.String(255))
    location = db.Column(db.String(50), default="Hyderabad")
    branch = db.Column(db.String(50))
    academic_year = db.Column(db.String(20))
    fee_type_id = db.Column(db.Integer, db.ForeignKey("feetypes.id"))
    percentage = db.Column(db.Numeric(10, 2)) # The value, e.g., 50.00 or flat amount like 1500
    is_percentage = db.Column(db.Boolean, default=True) # Flag: True=%, False=Flat Amount
    show_in_payment = db.Column(db.Boolean, default=False) # Flag: Show in Fee Payment dropdown
    
    fee_type = db.relationship("FeeType")


class FeeInstallment(db.Model, AuditMixin):
    __tablename__ = "fee_installments"
    __audit_module__ = "FEES"
    id = db.Column(db.Integer, primary_key=True)
    installment_no = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(100), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    last_pay_date = db.Column(db.Date, nullable=False)
    is_admission = db.Column(db.Boolean, default=False)
    description = db.Column(db.Text)
    fee_type_id = db.Column(db.Integer, db.ForeignKey("feetypes.id"), nullable=True)
    location = db.Column(db.String(50), default="Hyderabad")
    branch = db.Column(db.String(50))
    academic_year = db.Column(db.String(20))
    
    fee_type = db.relationship("FeeType")


class FeePayment(db.Model, AuditMixin):
    # STEP 2: FINAL fee_payments TABLE
    __tablename__ = "fee_payments"
    __audit_module__ = "FEES"
    id = db.Column("payment_id", db.Integer, primary_key=True, autoincrement=True)

    # Receipt - Not strict unique to allow line items per receipt (One receipt = Multiple Fee Rows)
    receipt_no = db.Column(db.String(50), nullable=False, index=True) 

    # Organization scope - Snapshot
    branch = db.Column(db.String(50), nullable=False) # Storing Name as ID is not available/consistent
    location = db.Column(db.String(50), nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)

    # Student snapshot
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    class_name = db.Column("class", db.String(50), nullable=False) # Snapshot of class
    section = db.Column(db.String(20)) # Snapshot of section

    # Installment / Fee Type
    installment_id = db.Column(db.Integer) # derived from FeeInstallment if possible
    installment_name = db.Column(db.String(100)) # e.g. "June Fee"
    fee_type = db.Column(db.String(100))   # Tuition, Transport, etc.

    # Amounts (VERY IMPORTANT)
    gross_amount = db.Column(db.Numeric(10, 2))   # total fee for this item
    concession_amount = db.Column(db.Numeric(10, 2))
    net_payable = db.Column(db.Numeric(10, 2)) # gross - concession
    amount_paid = db.Column(db.Numeric(10, 2)) # Amount paying NOW
    due_amount = db.Column(db.Numeric(10, 2)) # Remaining due after this payment

    # Payment info
    payment_mode = db.Column(db.String(50))
    transaction_ref = db.Column(db.String(100))
    payment_date = db.Column(db.Date)
    payment_month = db.Column(db.Integer) # Monthly Collection Report
    payment_year = db.Column(db.Integer) 

    note = db.Column(db.String(25))
    TransactionDetails=db.Column(db.String(100))
    
    # Cheque Specific Fields
    cheque_no = db.Column(db.String(50))
    bank_name = db.Column(db.String(100))
    cheque_date = db.Column(db.Date)
    
    collected_by = db.Column(db.Integer) # User ID
    collected_by_name = db.Column(db.String(100)) # User Name (Added per request)

    status = db.Column(db.Enum("A", "I"), default="A") # A=Active, I=Inactive (Cancelled)
    cancel_reason = db.Column(db.String(255)) # Reason for cancellation

    # Phase 2 additive linkage & accounting snapshot columns (null-safe for legacy rows)
    student_fee_id = db.Column(db.Integer, db.ForeignKey("studentfees.id"), nullable=True, index=True)
    receipt_transaction_id = db.Column(db.BigInteger, db.ForeignKey("fee_receipt_transactions.id"), nullable=True, index=True)
    txn_concession_amount = db.Column(db.Numeric(10, 2), nullable=True, default=None)
    pre_applied_concession_snapshot = db.Column(db.Numeric(10, 2), nullable=True, default=None)
    prior_paid_amount = db.Column(db.Numeric(10, 2), nullable=True, default=None)
    concession_origin_status = db.Column(
        db.Enum("EXPLICIT_TXN", "PRE_PHASE2_UNKNOWN", name="fee_concession_origin_status"),
        nullable=False,
        default="PRE_PHASE2_UNKNOWN",
        server_default="PRE_PHASE2_UNKNOWN",
    )

    student = db.relationship("Student")
    student_fee = db.relationship("StudentFee", foreign_keys=[student_fee_id])
    receipt_transaction = db.relationship(
        "FeeReceiptTransaction",
        back_populates="payments",
        foreign_keys=[receipt_transaction_id],
    )

    __table_args__ = (
        db.Index("idx_fee_payment_student_year_status", "student_id", "academic_year", "status"),
        db.Index("idx_fee_payment_sf_status", "student_fee_id", "status"),
    )

    @property
    def external_transaction_reference(self):
        return self.TransactionDetails

    @property
    def external_transaction_description(self):
        return self.transaction_ref



# ----------------------------------------------------------
# BRANCH & ORGANIZATION MANAGEMENT (PHASE 1)
# ----------------------------------------------------------

class OrgMaster(db.Model, AuditMixin):
    __tablename__ = "org_master"
    __audit_module__ = "SYSTEM"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    master_type = db.Column(db.Enum('LOCATION', 'ACADEMIC_YEAR'), nullable=False)
    code = db.Column(db.String(50), nullable=False)
    display_name = db.Column(db.String(100), nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    __table_args__ = (db.UniqueConstraint('master_type', 'code', name='_master_type_code_uc'),)

class Branch(db.Model, AuditMixin):
    __tablename__ = "branches"
    __audit_module__ = "SYSTEM"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    branch_code = db.Column(db.String(50), unique=True, nullable=False)
    branch_name = db.Column(db.String(100), nullable=False)
    location_code = db.Column(db.String(50)) # refers to org_master.code
    is_active = db.Column(db.Boolean, default=True)

class UserBranchAccess(db.Model, AuditMixin):
    __tablename__ = "user_branch_access"
    __audit_module__ = "SYSTEM"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=False)

    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=True)  # NULL = Permanent
    is_active = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.UniqueConstraint(
            'user_id', 
            'branch_id', 
            'start_date', 
            name='_user_branch_start_uc'
        ),
    )

    # Relationships
    branch = db.relationship("Branch", foreign_keys=[branch_id])

    user = db.relationship(
        "User",
        foreign_keys=[user_id]
    )

class UserClassAccess(db.Model, AuditMixin):
    __tablename__ = "user_class_access"
    __audit_module__ = "SYSTEM"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey("classes.id"), nullable=True)
    class_name = db.Column(db.String(50), nullable=True)
    is_active = db.Column(db.Boolean, default=True)

    # Relationships
    class_master = db.relationship("ClassMaster", foreign_keys=[class_id])
    user = db.relationship("User", foreign_keys=[user_id])

class BranchYearSequence(db.Model, AuditMixin):
    __tablename__ = "enrollment_sequences"
    __audit_module__ = "SYSTEM"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey("org_master.id"), nullable=False)
    
    admission_prefix = db.Column(db.String(20), nullable=False)
    last_admission_no = db.Column(db.Integer, default=0, nullable=False)
    
    receipt_prefix = db.Column(db.String(20), nullable=False)
    last_receipt_no = db.Column(db.Integer, default=0, nullable=False)
    
    remittance_prefix = db.Column(db.String(20), default="REM", server_default="REM", nullable=False)
    last_remittance_no = db.Column(db.Integer, default=0, server_default="0", nullable=False)

    __table_args__ = (
        db.UniqueConstraint('branch_id', 'academic_year_id', name='uq_branch_year_sequence'),
        db.CheckConstraint('last_admission_no >= 0', name='chk_admission_no_positive'),
        db.CheckConstraint('last_receipt_no >= 0', name='chk_receipt_no_positive'),
        db.CheckConstraint('last_remittance_no >= 0', name='chk_remittance_no_positive'),
    )


class StudentAcademicRecord(db.Model, AuditMixin):
    __tablename__ = "student_academic_records"
    __audit_module__ = "STUDENT"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)
    class_name = db.Column("class", db.String(20))
    section = db.Column(db.String(20))
    roll_number = db.Column(db.Integer)
    is_promoted = db.Column(db.Boolean, default=False)
    promoted_date = db.Column(db.DateTime)
    is_locked = db.Column(db.Boolean, default=False)
    locked_at = db.Column(db.DateTime)
    
    student = db.relationship("Student", backref=db.backref("academic_records", lazy=True))

    __table_args__ = (
        db.Index('idx_student_year', 'student_id', 'academic_year'),
        db.UniqueConstraint('student_id', 'academic_year', name='uq_student_academic_year'),
    )



# ----------------------------------------------------------
# ATTENDANCE MODEL
# ----------------------------------------------------------

class Attendance(db.Model, AuditMixin):
    __tablename__ = "attendance"
    __audit_module__ = "ATTENDANCE"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    status = db.Column(db.Enum("Present", "Absent", name="attendance_status"), default="Present")
    remarks = db.Column(db.String(255))
    update_count = db.Column(db.Integer, default=0)
    
    student = db.relationship("Student")
    
    # Branch and Year Segregation
    branch = db.Column(db.String(50))
    location = db.Column(db.String(50), default="Hyderabad")
    academic_year = db.Column(db.String(20))

    __table_args__ = (db.UniqueConstraint('student_id', 'date', name='_student_date_uc'),)


# ----------------------------------------------------------
# WEEKLY OFF & HOLIDAY CALENDAR
# ----------------------------------------------------------

class WeeklyOffRule(db.Model, AuditMixin):
    __tablename__ = "weekly_off_rule"
    __audit_module__ = "ATTENDANCE"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    branch_id = db.Column(db.Integer, db.ForeignKey('branches.id', ondelete='RESTRICT'), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='RESTRICT'), nullable=True)  # NULL = applies to all classes

    weekday = db.Column(db.Integer, nullable=False)      # 0=Monday … 6=Sunday
    week_number = db.Column(db.Integer, nullable=True)   # NULL=Every, 1-5=specific week of month

    academic_year = db.Column(db.String(20), nullable=False)

    active = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.UniqueConstraint('branch_id', 'class_id', 'weekday', 'week_number', 'academic_year',
                            name='uq_weekoff_rule'),
        db.CheckConstraint('weekday >= 0 AND weekday <= 6', name='chk_weekoff_weekday'),
        db.CheckConstraint('week_number IS NULL OR (week_number >= 1 AND week_number <= 5)', name='chk_weekoff_week_number'),
    )


class HolidayCalendar(db.Model, AuditMixin):
    __tablename__ = "holiday_calendar"
    __audit_module__ = "ATTENDANCE"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    branch_id = db.Column(db.Integer, db.ForeignKey('branches.id', ondelete='RESTRICT'), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='RESTRICT'), nullable=True)  # NULL = applies to all classes

    title = db.Column(db.String(150), nullable=False)

    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)

    holiday_for = db.Column(
        db.Enum("StudentOnly", "StaffOnly", "All", name="holiday_scope"),
        nullable=False,
        default="All"
    )

    description = db.Column(db.Text)
    display_order = db.Column(db.Integer)

    academic_year = db.Column(db.String(20), nullable=False)

    active = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.CheckConstraint('start_date <= end_date', name='chk_holiday_date_range'),
        db.Index('idx_holiday_dates', 'branch_id', 'start_date', 'end_date'),
    )


# ----------------------------------------------------------
#  Subject Master Model
# ----------------------------------------------------------
class SubjectMaster(db.Model, AuditMixin):
    __tablename__ = "subjectmaster"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    subject_name = db.Column(db.String(100), nullable=False)
    subject_name_urdu = db.Column(db.String(255), nullable=True)  # New field

    subject_type = db.Column(db.Enum('Hifz', 'Academic'), default='Academic')
    academic_year = db.Column(db.String(20)) # New: Scope to year
    is_active = db.Column(db.Boolean, default=True) # New: Active Status

class ClassSubjectAssignment(db.Model, AuditMixin):
    __tablename__ = "classsubjectassignment"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    class_id = db.Column(db.Integer, nullable=False) # Maps to classid
    subject_id = db.Column(db.Integer, nullable=False) # Maps to subjectid
    academic_year = db.Column(db.String(50), nullable=False) 
    location_name = db.Column(db.String(50), nullable=False)
    branch_name = db.Column(db.String(50), nullable=False) 

    __table_args__ = (
        db.UniqueConstraint('class_id', 'subject_id', 'academic_year', 'location_name', 'branch_name', name='uq_classsubject_context'),
    )

class StudentSubjectAssignment(db.Model, AuditMixin):
    __tablename__ = "studentsubjectassignment"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjectmaster.id"), nullable=False)
    academic_year = db.Column(db.String(50), nullable=False)
    branch = db.Column(db.String(50))
    status = db.Column(db.Boolean, default=True) # 1=Assigned, 0=Removed

    __table_args__ = (
        db.UniqueConstraint('student_id', 'subject_id', 'academic_year', name='uq_student_subject_assign'),
    )


class TestType(db.Model, AuditMixin):
    __tablename__ = "testtype"
    __audit_module__ = "ACADEMICS"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    test_name = db.Column(db.String(100), nullable=False)
    max_marks = db.Column(db.Integer, nullable=False)

    display_order = db.Column(db.Integer, nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)

    is_active = db.Column(db.Boolean, default=True)



class TestAttendanceMonth(db.Model, AuditMixin):
    __tablename__ = "test_attendance_months"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    test_id = db.Column(db.Integer, db.ForeignKey("testtype.id"), nullable=False)
    
    # Context
    branch = db.Column(db.String(50), nullable=False)
    class_id = db.Column(db.Integer, nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)
    
    month = db.Column(db.Integer, nullable=False) # 1-12
    year = db.Column(db.Integer, nullable=False)
    
    # Relationship
    test_type = db.relationship("TestType")

    __table_args__ = (
        db.UniqueConstraint('test_id', 'branch', 'class_id', 'academic_year', 'month', 'year', name='uq_test_context_month'),
    )


class ClassTest(db.Model, AuditMixin):
    __tablename__ = "class_test"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    academic_year = db.Column(db.String(50), nullable=False)
    branch = db.Column(db.String(50), nullable=False)
    location = db.Column(db.String(50), nullable=False)
    
    class_id = db.Column(db.Integer, nullable=False)
    test_id = db.Column(db.Integer, nullable=False)

    test_order = db.Column(db.Integer, nullable=False)

    status = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.UniqueConstraint('academic_year', 'branch', 'class_id', 'test_id', name='uniq_class_test'),
        db.UniqueConstraint('academic_year', 'branch', 'class_id', 'test_order', name='uniq_test_order')
    )

class ClassTestSubject(db.Model, AuditMixin):
    __tablename__ = "class_test_subjects"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    class_test_id = db.Column(db.Integer, db.ForeignKey("class_test.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjectmaster.id"), nullable=False)
    max_marks = db.Column(db.Integer, nullable=False)
    subject_order = db.Column(db.Integer, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('class_test_id', 'subject_id', name='uniq_class_test_subject'),
        db.UniqueConstraint('class_test_id', 'subject_order', name='uniq_subject_order_per_test')
    )

class StudentTestAssignment(db.Model, AuditMixin):
    __tablename__ = "student_test_assignments"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    class_test_id = db.Column(db.Integer, db.ForeignKey("class_test.id"), nullable=False)
    
    academic_year = db.Column(db.String(50), nullable=False)
    branch = db.Column(db.String(50))
    location = db.Column(db.String(50), default="Hyderabad")
    
    status = db.Column(db.Boolean, default=True) # True=Assigned, False=Unassigned

    __table_args__ = (
        db.UniqueConstraint('student_id', 'class_test_id', name='uniq_student_test_assign'),
    )


class GradeScale(db.Model, AuditMixin):
    __tablename__ = "grade_scales"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    scale_name = db.Column(db.String(100), nullable=False)
    scale_description = db.Column(db.String(255))

    # Context scope
    location = db.Column(db.String(50), nullable=False)
    branch = db.Column(db.String(50), default="All") # Default to All for location-wide
    academic_year = db.Column(db.String(50), nullable=False)
    
    total_marks = db.Column(db.Integer, nullable=False, default=100) # Added default for migration safety, though should be explicit

    is_active = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.UniqueConstraint('scale_name', 'academic_year', 'branch', 'total_marks', name='uq_grade_scale_context'),
    )

class GradeScaleDetails(db.Model, AuditMixin):
    __tablename__ = "grade_scale_details"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    grade_scale_id = db.Column(db.Integer, db.ForeignKey('grade_scales.id', ondelete="CASCADE"), nullable=False)

    grade = db.Column(db.String(5), nullable=False)
    min_marks = db.Column(db.Integer, nullable=False)
    max_marks = db.Column(db.Integer, nullable=False)
    description = db.Column(db.String(255)) # Added per user request

    is_active = db.Column(db.Boolean, default=True)
    
    grade_scale = db.relationship("GradeScale", backref=db.backref("details", cascade="all, delete-orphan"))


    __table_args__ = (
        db.UniqueConstraint('grade_scale_id', 'min_marks', 'max_marks', name='uq_grade_range'),
    )


class StudentMarks(db.Model, AuditMixin):
    __tablename__ = "student_marks"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    class_test_id = db.Column(db.Integer, db.ForeignKey("class_test.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjectmaster.id"), nullable=False)

    marks_obtained = db.Column(db.Numeric(5, 2), default=None)
    is_absent = db.Column(db.Boolean, nullable=False, default=False)

    # Context snapshot for reporting/history
    academic_year = db.Column(db.String(20), nullable=False)
    branch = db.Column(db.String(100), nullable=False)
    class_id = db.Column(db.Integer, nullable=False)
    section = db.Column(db.String(20))

    # Relationships
    student = db.relationship("Student")
    class_test = db.relationship("ClassTest")
    subject = db.relationship("SubjectMaster")

    __table_args__ = (
        db.UniqueConstraint('student_id', 'class_test_id', 'subject_id', name='uq_student_test_subject'),
        db.Index('idx_student_marks_test', 'class_test_id'),
        db.Index('idx_student_marks_student', 'student_id'),
    )


class DocumentType(db.Model, AuditMixin):
    __tablename__ = "document_types"
    __audit_module__ = "STUDENT"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, default=True)


class StudentDocument(db.Model, AuditMixin):
    __tablename__ = "student_documents"
    __audit_module__ = "STUDENT"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, db.ForeignKey('students.student_id', ondelete='CASCADE'), nullable=False)
    document_type_id = db.Column(db.Integer, db.ForeignKey('document_types.id', ondelete='RESTRICT'), nullable=False)
    document_no = db.Column(db.String(100))
    issued_by = db.Column(db.String(100))
    issue_date = db.Column(db.Date)
    notes = db.Column(db.Text)
    file_name = db.Column(db.String(255))
    file_path = db.Column(db.String(500))
    file_size = db.Column(db.Integer)
    mime_type = db.Column(db.String(100))
    is_verified = db.Column(db.Boolean, default=False)
    verified_by = db.Column(db.Integer)
    verified_at = db.Column(db.DateTime)
    document_type = db.relationship("DocumentType")
    student = db.relationship("Student")

    __table_args__ = (
        db.UniqueConstraint('student_id', 'document_type_id', name='uq_student_doc_type'),
    )


# ----------------------------------------------------------
# HIFZ PROGRESS DOMAIN
# ----------------------------------------------------------

class HifzProgram(db.Model, AuditMixin):
    __tablename__ = "hifz_programs"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    program_name = db.Column(db.String(100), unique=True, nullable=False) # e.g. "Hifz + Nazira", "Hifz"
    total_months = db.Column(db.Integer, nullable=False)
    total_paras = db.Column(db.Integer, nullable=False)
    is_active = db.Column(db.Boolean, default=True)


class StudentHifzProgress(db.Model, AuditMixin):
    __tablename__ = "student_hifz_progress"
    __audit_module__ = "ACADEMICS"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    academic_year = db.Column(db.String(50), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey("testtype.id"), nullable=True)
    completed_months = db.Column(db.Integer, nullable=False)
    completed_paras = db.Column(db.Numeric(5, 2), nullable=False)
    
    student = db.relationship("Student")

    __table_args__ = (
        db.UniqueConstraint('student_id', 'academic_year', 'test_id', 'completed_months', name='uq_student_hifz_month'),
    )

# ----------------------------------------------------------
# PETTY CASH
# ----------------------------------------------------------

class PettyCashLedger(db.Model, AuditMixin):
    __tablename__ = "petty_cash_ledger"
    __audit_module__ = "PETTY_CASH"
    
    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    ledger_name = db.Column(db.String(255), nullable=False)
    ledger_type = db.Column(db.Enum('Direct', 'Indirect'), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, server_default=db.text('1'))


class PettyCash(db.Model, AuditMixin):
    __tablename__ = "petty_cash"
    __audit_module__ = "PETTY_CASH"
    
    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branches.id'), nullable=False)
    transaction_date = db.Column(db.Date, nullable=False)
    voucher_name = db.Column(db.String(255), nullable=False)
    voucher_type = db.Column(db.Enum('Payment', 'Received'), nullable=False)
    ledger_id = db.Column(db.BigInteger, db.ForeignKey('petty_cash_ledger.id'), nullable=False)
    paid_to = db.Column(db.String(255))
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_mode = db.Column(db.Enum('Cash', 'UPI'), nullable=False)
    academic_year = db.Column(db.String(20), nullable=False)
    description = db.Column(db.Text, nullable=True)
    approval_status = db.Column(db.Enum('Pending', 'Approved', 'Rejected'), server_default='Pending', default='Pending')
    approved_by = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, server_default=db.text('1'), default=True)

    __table_args__ = (
        db.Index('idx_petty_cash_branch_year', 'branch_id', 'academic_year'),
        db.Index('idx_petty_cash_date', 'transaction_date'),
    )

    # Relationships
    branch = db.relationship("Branch")
    ledger = db.relationship("PettyCashLedger")
    items = db.relationship("PettyCashVoucherItem", backref="petty_cash_voucher", cascade="all, delete-orphan", lazy=True)


class PettyCashVoucherItem(db.Model, AuditMixin):
    __tablename__ = "petty_cash_voucher_items"
    __audit_module__ = "PETTY_CASH"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    petty_cash_id = db.Column(db.BigInteger, db.ForeignKey('petty_cash.id'), nullable=False)
    item_name = db.Column(db.String(255), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)


class PettyCashFundAllocation(db.Model, AuditMixin):
    __tablename__ = "petty_cash_fund_allocations"
    __audit_module__ = "PETTY_CASH"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branches.id'), nullable=False)
    allocation_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    remarks = db.Column(db.Text, nullable=True)
    approved_by = db.Column(db.String(100), nullable=True)
    academic_year = db.Column(db.String(20), nullable=False)
    is_active = db.Column(db.Boolean, default=True)

    branch = db.relationship("Branch")

# Parameter Table

class ParameterTable(db.Model, AuditMixin):
    __tablename__ = "parameter_table"
    __audit_module__ = "PARAMETER_TABLE"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    #branch_id = db.Column(db.Integer, db.ForeignKey('branches.id'), nullable=True)
    parameter_name = db.Column(db.String(255), nullable=False)
    parameter_value = db.Column(db.String(255), nullable=False)
    parameter_type = db.Column(db.String(255), nullable=False)
    parameter_description = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, default=True)      

    # branch = db.relationship("Branch")
# ----------------------------------------------------------
# CASH REMITTANCE & DEPOSITS (TO CORPORATE OFFICE)
# ----------------------------------------------------------

class RemittanceMaster(db.Model, AuditMixin):
    __tablename__ = "remittance_master"
    __audit_module__ = "REMITTANCE"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    remittance_no = db.Column(db.String(50), unique=True, nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=False, index=True)
    business_date = db.Column(db.Date, nullable=False, index=True)
    academic_year = db.Column(db.String(20), nullable=True, index=True) # Tagged academic year (e.g. 2026-2027)
    
    deposit_type = db.Column(db.String(50), default="Corporate Office", server_default="Corporate Office", nullable=False)
    bank_name = db.Column(db.String(100), nullable=True)
    account_number = db.Column(db.String(100), nullable=True)
    reference_no = db.Column(db.String(100), nullable=True)       # Bank deposit slip ID / Challan / Messenger name
    
    cash_in_hand = db.Column(db.Numeric(12, 2), nullable=False)   # Read-only system snapshot
    deposit_amount = db.Column(db.Numeric(12, 2), nullable=False) # Manually entered deposit amount
    remaining_cash = db.Column(db.Numeric(12, 2), nullable=False) # Computed carry-forward balance
    
    attachment_path = db.Column(db.String(255), nullable=True)    # Deposit slip / voucher attachment
    
    status = db.Column(db.Enum("Pending", "Approved", "Rejected"), default="Pending", server_default="Pending", nullable=False)
    remarks = db.Column(db.Text, nullable=True)                   # Notes or rejection reason
    
    approved_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, default=True, server_default=db.text("1"), nullable=False)

    # Relationships
    branch = db.relationship("Branch")
    denominations = db.relationship("RemittanceDenomination", backref="remittance", cascade="all, delete-orphan", lazy=True)
    receipts = db.relationship("RemittanceReceipt", backref="remittance", cascade="all, delete-orphan", lazy=True)
    approver = db.relationship("User", foreign_keys=[approved_by])


class RemittanceDenomination(db.Model, AuditMixin):
    __tablename__ = "remittance_denominations"
    __audit_module__ = "REMITTANCE"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    remittance_id = db.Column(db.BigInteger, db.ForeignKey("remittance_master.id", ondelete="CASCADE"), nullable=False, index=True)
    denomination = db.Column(db.Integer, nullable=False)          # e.g., 2000, 500, 200, 100...
    quantity = db.Column(db.Integer, nullable=False, default=0)
    amount = db.Column(db.Numeric(12, 2), nullable=False)


class RemittanceReceipt(db.Model, AuditMixin):
    __tablename__ = "remittance_receipts"
    __audit_module__ = "REMITTANCE"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    remittance_id = db.Column(db.BigInteger, db.ForeignKey("remittance_master.id", ondelete="CASCADE"), nullable=False, index=True)
    fee_receipt_id = db.Column(db.Integer, db.ForeignKey("fee_payments.payment_id"), nullable=False, index=True)
    receipt_amount = db.Column(db.Numeric(12, 2), nullable=False)

    fee_payment = db.relationship("FeePayment")

# -------------------------------------------------------
# Hifz Reward Prize Model
# -------------------------------------------------------

class HifzReward(db.Model, AuditMixin):
    __tablename__ = "hifzrewards_master"
    __audit_module__ = "ACADEMICS"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    para_number = db.Column(db.String(100), nullable=False, index=True)
    days_limit = db.Column(db.Integer, nullable=False)

    excellent_amount = db.Column(db.Numeric(10, 2), nullable=False)
    very_good_amount = db.Column(db.Numeric(10, 2), nullable=False)
    good_amount = db.Column(db.Numeric(10, 2), nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            "para_number",
            "days_limit",
            name="uq_hifz_reward_para_days_limit"
        ),
    )


class StudentHifzReward(db.Model, AuditMixin):
    __tablename__ = "student_hifz_rewards"
    __audit_module__ = "ACADEMICS"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.student_id"),
        nullable=False
    )
    reward_rule_id = db.Column(
        db.Integer,
        db.ForeignKey("hifzrewards_master.id"),
        nullable=False
    )

    para_number = db.Column(db.String(100), nullable=False)
    no_of_days = db.Column(db.Integer, nullable=False)

    performance_type = db.Column(
        db.Enum("Excellent", "Very Good", "Good"),
        nullable=False
    )

    # Saved at the time of entry, so old rewards do not change
    # when Settings changes later.
    days_limit_snapshot = db.Column(db.Integer, nullable=False)
    is_eligible = db.Column(db.Boolean, nullable=False, default=False)
    reward_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0)

    completed_date = db.Column(db.Date, nullable=False, default=date.today)

    student = db.relationship("Student")
    reward_rule = db.relationship("HifzReward")

    __table_args__ = (
        db.UniqueConstraint(
            "student_id",
            "para_number",
            name="uq_student_hifz_reward_para"
        ),
    )


# ----------------------------------------------------------
# PHASE 2 UNIFIED FEE ACCOUNTING & RECONCILIATION MODELS
# ----------------------------------------------------------

class FeeReceiptTransaction(db.Model, AuditMixin):
    __tablename__ = "fee_receipt_transactions"
    __audit_module__ = "FEES"

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    receipt_no = db.Column(db.String(50), unique=True, nullable=True, index=True)

    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=False, index=True)
    academic_year = db.Column(db.String(20), nullable=False)

    idempotency_key = db.Column(db.String(64), nullable=False)
    request_payload_hash = db.Column(db.String(64), nullable=False)
    lifecycle_status = db.Column(
        db.Enum("PENDING", "POSTED", "CANCELLED", name="fee_receipt_lifecycle_status"),
        nullable=False,
        default="POSTED",
        server_default="POSTED",
    )
    allocation_count = db.Column(db.Integer, nullable=False)

    total_gross_amount = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    total_txn_concession = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    total_net_payable = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    total_amount_paid = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))

    payment_mode = db.Column(db.String(50), nullable=True)
    payment_date = db.Column(db.Date, nullable=True)
    note = db.Column(db.String(100), nullable=True)
    external_transaction_reference = db.Column(db.String(100), nullable=True)
    external_transaction_description = db.Column(db.String(255), nullable=True)

    cheque_no = db.Column(db.String(50), nullable=True)
    bank_name = db.Column(db.String(100), nullable=True)
    cheque_date = db.Column(db.Date, nullable=True)

    collected_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    collected_by_name = db.Column(db.String(100), nullable=True)

    cancelled_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancel_reason = db.Column(db.String(255), nullable=True)

    student = db.relationship("Student")
    branch_obj = db.relationship("Branch")
    payments = db.relationship(
        "FeePayment",
        back_populates="receipt_transaction",
        foreign_keys="FeePayment.receipt_transaction_id",
        lazy=True,
    )
    reversals = db.relationship(
        "FeePaymentReversal",
        back_populates="receipt_transaction",
        foreign_keys="FeePaymentReversal.receipt_transaction_id",
        lazy=True,
    )

    __table_args__ = (
        db.UniqueConstraint("branch_id", "idempotency_key", name="uq_fee_receipt_branch_idempotency"),
        db.CheckConstraint("allocation_count >= 1", name="chk_fee_receipt_allocation_count"),
        db.Index("idx_fee_receipt_student_year", "student_id", "academic_year"),
        db.Index("idx_fee_receipt_branch_status", "branch_id", "lifecycle_status"),
    )


class FeePaymentReversal(db.Model):
    """Append-only immutable reversal ledger (strictly NO AuditMixin / NO updated_* columns)."""
    __tablename__ = "fee_payment_reversals"
    __audit_module__ = "FEES"

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    original_payment_id = db.Column(
        db.Integer,
        db.ForeignKey("fee_payments.payment_id"),
        nullable=False,
        unique=True,
    )
    receipt_transaction_id = db.Column(
        db.BigInteger,
        db.ForeignKey("fee_receipt_transactions.id"),
        nullable=True,
        index=True,
    )
    student_fee_id = db.Column(db.Integer, db.ForeignKey("studentfees.id"), nullable=True, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False, index=True)
    receipt_no = db.Column(db.String(50), nullable=False, index=True)

    reversed_amount_paid = db.Column(db.Numeric(10, 2), nullable=False)
    reversed_txn_concession = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    preserved_pre_concession = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))

    reason = db.Column(db.String(255), nullable=False)
    reversed_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    reversed_at = db.Column(db.DateTime, nullable=False, default=get_now)
    created_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=get_now)

    original_payment = db.relationship("FeePayment", foreign_keys=[original_payment_id])
    receipt_transaction = db.relationship(
        "FeeReceiptTransaction",
        back_populates="reversals",
        foreign_keys=[receipt_transaction_id],
    )
    student_fee = db.relationship("StudentFee", foreign_keys=[student_fee_id])
    student = db.relationship("Student", foreign_keys=[student_id])

    __table_args__ = (
        db.UniqueConstraint("original_payment_id", name="uq_fee_payment_reversal_original"),
    )

    def __init__(self, **kwargs):
        super().__init__()
        for k, v in kwargs.items():
            if not hasattr(type(self), k):
                raise TypeError(f"{k!r} is an invalid keyword argument for {type(self).__name__}")
            setattr(self, k, v)


class StudentFeeAdjustment(db.Model):
    """Gate 2D maker-checker ledger for resolving legacy StudentFee discrepancies."""
    __tablename__ = "student_fee_adjustments"
    __audit_module__ = "FEES"

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    student_fee_id = db.Column(db.Integer, db.ForeignKey("studentfees.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=False, index=True)
    academic_year = db.Column(db.String(20), nullable=False)

    adjustment_scope = db.Column(
        db.Enum("PAID_BALANCE", "CONCESSION", "BOTH", name="student_fee_adjustment_scope"),
        nullable=False,
    )
    delta_paid_amount = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    delta_concession = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))

    old_paid_amount = db.Column(db.Numeric(10, 2), nullable=True)
    new_paid_amount = db.Column(db.Numeric(10, 2), nullable=True)
    old_concession = db.Column(db.Numeric(10, 2), nullable=True)
    new_concession = db.Column(db.Numeric(10, 2), nullable=True)
    old_due_amount = db.Column(db.Numeric(10, 2), nullable=True)
    new_due_amount = db.Column(db.Numeric(10, 2), nullable=True)

    reason = db.Column(db.String(500), nullable=False)
    evidence_reference = db.Column(db.String(255), nullable=False)

    approval_status = db.Column(
        db.Enum("PROPOSED", "APPROVED", "REJECTED", name="student_fee_adjustment_status"),
        nullable=False,
        default="PROPOSED",
        server_default="PROPOSED",
    )
    proposed_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=False)
    proposed_at = db.Column(db.DateTime, nullable=False, default=get_now)
    approved_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    rejection_reason = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=get_now)

    student_fee = db.relationship("StudentFee", foreign_keys=[student_fee_id])
    student = db.relationship("Student", foreign_keys=[student_id])
    branch_obj = db.relationship("Branch", foreign_keys=[branch_id])

    __table_args__ = (
        db.CheckConstraint(
            "approved_by IS NULL OR approved_by <> proposed_by",
            name="chk_sfa_maker_checker_distinct",
        ),
        db.Index("idx_sfa_sf_status", "student_fee_id", "approval_status"),
    )

    def __init__(self, **kwargs):
        super().__init__()
        for k, v in kwargs.items():
            if not hasattr(type(self), k):
                raise TypeError(f"{k!r} is an invalid keyword argument for {type(self).__name__}")
            setattr(self, k, v)


class ConcessionRequest(db.Model, AuditMixin):
    """Student-level concession request workflow: Accountant requests, Admin/Director approves."""
    __tablename__ = "concession_requests"
    __audit_module__ = "FEES"

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False, index=True)
    student_fee_id = db.Column(db.Integer, db.ForeignKey("studentfees.id"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id"), nullable=True, index=True)
    branch = db.Column(db.String(50), nullable=False)
    academic_year = db.Column(db.String(20), nullable=False, index=True)

    concession_title = db.Column(db.String(100), nullable=False)
    requested_amount = db.Column(db.Numeric(10, 2), nullable=False)
    approved_amount = db.Column(db.Numeric(10, 2), nullable=True)

    status = db.Column(
        db.Enum("Pending", "Approved", "Rejected", name="concession_request_status"),
        nullable=False,
        default="Pending",
        server_default="Pending",
    )
    remarks = db.Column(db.String(500), nullable=True)
    rejection_reason = db.Column(db.String(500), nullable=True)

    requested_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=False)
    requested_by_name = db.Column(db.String(100), nullable=True)
    requested_at = db.Column(db.DateTime, nullable=False, default=get_now)

    approved_by = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    approved_by_name = db.Column(db.String(100), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)

    student_document_id = db.Column(
        db.Integer,
        db.ForeignKey("student_documents.id"),
        nullable=True,
        index=True,
    )
    document_type_name = db.Column(db.String(100), nullable=True)
    document_file_name = db.Column(db.String(255), nullable=True)

    student = db.relationship("Student", foreign_keys=[student_id])
    student_fee = db.relationship("StudentFee", foreign_keys=[student_fee_id])
    branch_obj = db.relationship("Branch", foreign_keys=[branch_id])
    student_document = db.relationship("StudentDocument", foreign_keys=[student_document_id])

    __table_args__ = (
        db.CheckConstraint("requested_amount > 0", name="chk_cr_requested_positive"),
        db.Index("idx_cr_status_branch_year", "status", "branch_id", "academic_year"),
        db.Index("idx_cr_sf_status", "student_fee_id", "status"),
    )


# ----------------------------------------------------------
# PHASE 2 ORM IMMUTABILITY LISTENERS
# ----------------------------------------------------------

_FROZEN_FEE_PAYMENT_FIELDS = (
    "gross_amount",
    "concession_amount",
    "txn_concession_amount",
    "pre_applied_concession_snapshot",
    "net_payable",
    "prior_paid_amount",
    "amount_paid",
    "due_amount",
    "student_id",
    "student_fee_id",
    "receipt_no",
    "receipt_transaction_id",
    "concession_origin_status",
)

_FROZEN_FEE_RECEIPT_FIELDS = (
    "receipt_no",
    "student_id",
    "branch_id",
    "academic_year",
    "idempotency_key",
    "request_payload_hash",
    "allocation_count",
    "total_gross_amount",
    "total_txn_concession",
    "total_net_payable",
    "total_amount_paid",
)

_FROZEN_ADJUSTMENT_PROPOSAL_FIELDS = (
    "student_fee_id",
    "student_id",
    "branch_id",
    "academic_year",
    "adjustment_scope",
    "delta_paid_amount",
    "delta_concession",
    "reason",
    "evidence_reference",
    "proposed_by",
    "proposed_at",
    "created_at",
)


def _attr_value_changed(state, field_name):
    if field_name not in state.attrs:
        return False
    history = state.attrs[field_name].history
    if not history.has_changes():
        return False
    old_vals = history.deleted
    new_vals = history.added
    if old_vals and new_vals and old_vals[0] == new_vals[0]:
        return False
    return True


def _get_status_transition(state, connection, pk_col, status_col, field_name):
    """Return (old_status, new_status), falling back to DB when history.deleted is empty."""
    history = state.attrs[field_name].history
    old_status = history.deleted[0] if history.deleted else None
    new_status = history.added[0] if history.added else getattr(state.object, field_name)
    if not history.deleted:
        pk_val = getattr(state.object, pk_col.key)
        if pk_val is not None:
            old_status = connection.execute(
                select(status_col).where(pk_col == pk_val)
            ).scalar_one_or_none()
    return old_status, new_status


@event.listens_for(FeePaymentReversal, "before_update")
def _prevent_reversal_update(mapper, connection, target):
    raise ImmutableLedgerError("fee_payment_reversals is append-only and cannot be updated.")


@event.listens_for(FeePaymentReversal, "before_delete")
def _prevent_reversal_delete(mapper, connection, target):
    raise ImmutableLedgerError("fee_payment_reversals is append-only and cannot be deleted.")


@event.listens_for(FeePayment, "before_delete")
def _prevent_fee_payment_delete(mapper, connection, target):
    raise ImmutableLedgerError("fee_payments rows cannot be deleted; use controlled cancellation.")


@event.listens_for(FeePayment, "before_update")
def _enforce_fee_payment_immutability(mapper, connection, target):
    state = inspect(target)
    for field_name in _FROZEN_FEE_PAYMENT_FIELDS:
        if _attr_value_changed(state, field_name):
            raise ImmutableLedgerError(
                f"FeePayment.{field_name} is immutable after creation."
            )
    if _attr_value_changed(state, "status"):
        old_status, new_status = _get_status_transition(
            state, connection, FeePayment.id, FeePayment.status, "status"
        )
        if old_status == "I" and new_status != "I":
            raise ImmutableLedgerError(
                "Cancelled FeePayment (status='I') cannot be re-activated."
            )


@event.listens_for(FeeReceiptTransaction, "before_delete")
def _prevent_fee_receipt_delete(mapper, connection, target):
    raise ImmutableLedgerError("fee_receipt_transactions rows cannot be deleted.")


@event.listens_for(FeeReceiptTransaction, "before_update")
def _enforce_fee_receipt_immutability(mapper, connection, target):
    state = inspect(target)
    for field_name in _FROZEN_FEE_RECEIPT_FIELDS:
        if _attr_value_changed(state, field_name):
            raise ImmutableLedgerError(
                f"FeeReceiptTransaction.{field_name} is immutable after creation."
            )
    if _attr_value_changed(state, "lifecycle_status"):
        old_status, new_status = _get_status_transition(
            state,
            connection,
            FeeReceiptTransaction.id,
            FeeReceiptTransaction.lifecycle_status,
            "lifecycle_status",
        )
        if old_status == "CANCELLED" and new_status != "CANCELLED":
            raise ImmutableLedgerError(
                "Cancelled FeeReceiptTransaction cannot transition back to POSTED or PENDING."
            )
        if old_status == "POSTED" and new_status == "PENDING":
            raise ImmutableLedgerError(
                "Posted FeeReceiptTransaction cannot transition back to PENDING."
            )


@event.listens_for(StudentFeeAdjustment, "before_delete")
def _prevent_adjustment_delete(mapper, connection, target):
    raise ImmutableLedgerError("student_fee_adjustments rows cannot be deleted.")


@event.listens_for(StudentFeeAdjustment, "before_update")
def _enforce_adjustment_immutability(mapper, connection, target):
    state = inspect(target)
    status_hist = state.attrs["approval_status"].history
    prior_status = (
        status_hist.deleted[0]
        if status_hist.has_changes() and status_hist.deleted
        else target.approval_status
    )
    if prior_status in ("APPROVED", "REJECTED"):
        raise ImmutableLedgerError(
            f"Finalized StudentFeeAdjustment ({prior_status}) is permanently immutable."
        )
    for field_name in _FROZEN_ADJUSTMENT_PROPOSAL_FIELDS:
        if _attr_value_changed(state, field_name):
            raise ImmutableLedgerError(
                f"StudentFeeAdjustment.{field_name} is immutable once proposed."
            )


# ----------------------------------------------------------
# GLOBAL AUDIT EVENT LISTENERS
# ----------------------------------------------------------

VALID_AUDIT_ACTIONS = {
    "CREATE",
    "UPDATE",
    "DELETE",
    "SOFT_DELETE",
    "LOGIN",
    "LOGOUT"
}

@event.listens_for(db.session, "before_flush")
def receive_before_flush(session, flush_context, instances):

    # Only run inside request context
    if not has_request_context():
        return

    user_id = getattr(g, "user_id", None)

    # Nginx-safe IP detection
    ip_address = request.headers.get(
        "X-Forwarded-For",
        request.remote_addr
    )

    # -------------------------
    # HELPER: Get Primary Key
    # -------------------------
    def get_record_id(obj):
        state = inspect(obj)
        pk = state.identity
        return str(pk[0]) if pk else None

    # -------------------------
    # HELPER: Make JSON-safe
    # -------------------------
    def _make_serializable(val):
        if isinstance(val, datetime):
            return val.isoformat()
        if isinstance(val, date):
            return val.isoformat()
        if isinstance(val, Decimal):
            return float(val)
        return val

    # =========================================================
    # AUTO-FILL created_by / updated_by on NEW objects
    # =========================================================
    for obj in session.new:
        if isinstance(obj, AuditMixin) and not isinstance(obj, AuditLog):
            if user_id is not None:
                if obj.created_by is None:
                    obj.created_by = user_id
                obj.updated_by = user_id
            now = get_now()
            if obj.created_at is None:
                obj.created_at = now
            obj.updated_at = now

    # =========================================================
    # AUTO-FILL updated_by on DIRTY objects
    # =========================================================
    for obj in session.dirty:
        if isinstance(obj, AuditMixin) and not isinstance(obj, AuditLog):
            if user_id is not None:
                obj.updated_by = user_id
            obj.updated_at = get_now()

    # =========================================================
    # INSERT
    # =========================================================
    for obj in session.new:

        if not isinstance(obj, (AuditMixin, FeePaymentReversal, StudentFeeAdjustment)) or isinstance(obj, AuditLog):
            continue

        if obj.__tablename__ == "audit_logs":
            continue

        new_data = {}
        for col in obj.__table__.columns:
            try:
                value = getattr(obj, col.name)
                new_data[col.name] = _make_serializable(value)
            except Exception:
                new_data[col.name] = None
        
        module = getattr(obj, "__audit_module__", "GENERAL")
        action = "CREATE"
        if action not in VALID_AUDIT_ACTIONS:
            continue

        log = AuditLog(
            table_name=obj.__tablename__,
            record_id=None,  # PK may not exist yet (before flush)
            module=module,
            action=action,
            old_data=None,
            new_data=new_data,
            user_id=user_id,
            ip_address=ip_address,
            timestamp=get_now()
        )

        session.add(log)

    # =========================================================
    # UPDATE
    # =========================================================
    for obj in session.dirty:

        if not isinstance(obj, (AuditMixin, StudentFeeAdjustment)) or isinstance(obj, AuditLog):
            continue

        if obj.__tablename__ == "audit_logs":
            continue

        if not session.is_modified(obj, include_collections=False):
            continue

        state = inspect(obj)

        old_data = {}
        new_data = {}

        for col in obj.__table__.columns:
            attr = state.attrs.get(col.key)
            if not attr:
                continue

            hist = attr.history

            if not hist.has_changes():
                continue

            old_value = hist.deleted[0] if hist.deleted else None
            new_value = hist.added[0] if hist.added else None

            old_data[col.key] = _make_serializable(old_value)
            new_data[col.key] = _make_serializable(new_value)

        if old_data:
            module = getattr(obj, "__audit_module__", "GENERAL")
            action = "UPDATE"
            if action not in VALID_AUDIT_ACTIONS:
                continue

            log = AuditLog(
                table_name=obj.__tablename__,
                record_id=get_record_id(obj),
                module=module,
                action=action,
                old_data=old_data,
                new_data=new_data,
                user_id=user_id,
                ip_address=ip_address,
                timestamp=get_now()
            )

            session.add(log)

    # =========================================================
    # DELETE
    # =========================================================
    for obj in session.deleted:

        if not isinstance(obj, AuditMixin) or isinstance(obj, AuditLog):
            continue

        if obj.__tablename__ == "audit_logs":
            continue

        old_data = {}
        for col in obj.__table__.columns:
            try:
                old_data[col.name] = _make_serializable(getattr(obj, col.name))
            except Exception:
                old_data[col.name] = None
                
        module = getattr(obj, "__audit_module__", "GENERAL")
        action = "DELETE"
        if action not in VALID_AUDIT_ACTIONS:
            continue

        log = AuditLog(
            table_name=obj.__tablename__,
            record_id=get_record_id(obj),
            module=module,
            action=action,
            old_data=old_data,
            new_data=None,
            user_id=user_id,
            ip_address=ip_address,
            timestamp=get_now()
        )

        session.add(log)
