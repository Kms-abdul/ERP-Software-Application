/**
 * Canonical Phase 2 / Gate 1A frontend financial types.
 * Backend owns all authoritative arithmetic; these types reflect the read model.
 */

export interface InstallmentReadView {
  sr: number;
  student_fee_id: number;
  fee_type_id: number;
  title: string;
  month: string;
  status: string;
  due_date?: string | null;

  // Legacy fields kept for transition compatibility
  payable: number;
  paid: boolean;
  paidAmount: number;
  dueAmount: number;
  concession: number;
  pending_concession_requested?: number;

  // Gate 1A raw stored string snapshots
  raw_stored_gross?: string;
  raw_stored_concession?: string;
  raw_stored_paid?: string;
  raw_stored_due?: string;
  raw_stored_status?: string | null;

  // Gate 1A canonical quantized fields
  gross_fee?: number;
  net_payable?: number;
  raw_net_payable?: number;
  stored_due_amount?: number;
  calculated_due_amount?: number;
  overpaid_amount?: number;
  balance_discrepancy?: number;

  // Explicit settlement semantics
  legacy_paid?: boolean;
  is_settled?: boolean;
  is_paid_in_cash?: boolean;
  has_cash_collection?: boolean;
  balance_status?: 'Paid' | 'Partial' | 'Pending' | 'Discrepancy' | string;
  settlement_reason?: string;

  // Anomaly & diagnostic flags
  has_negative_gross?: boolean;
  has_negative_concession?: boolean;
  has_negative_paid?: boolean;
  has_negative_stored_due?: boolean;
  has_sub_cent_precision?: boolean;
  has_concession_overflow?: boolean;
  has_overpayment?: boolean;
  has_balance_discrepancy?: boolean;
  has_status_discrepancy?: boolean;
  has_any_anomaly?: boolean;
}

export interface StudentFeeSummary {
  student_id: number;
  name: string;
  admNo: string;
  class: string;
  section: string;
  fatherName: string;
  fatherPhone: string | number;
  branch: string;

  // Legacy fields
  total_fee: number;
  paid_amount: number;
  due_amount: number;
  concession: number;
  balance?: number;
  status: string;

  // Canonical summary fields
  gross_fee?: number;
  net_payable?: number;
  stored_due_amount?: number;
  calculated_due_amount?: number;
  balance_discrepancy?: number;
  has_balance_discrepancy?: boolean;
  has_any_anomaly?: boolean;
  is_settled?: boolean;
  is_paid_in_cash?: boolean;
  has_cash_collection?: boolean;
  balance_status?: string;
  settlement_reason?: string;
}

export interface ReceiptLineItem {
  payment_id?: number;
  title?: string;
  installment?: string;
  installment_name?: string;
  fee_type?: string;
  fee_type_str?: string;
  gross_amount: string | number;
  concession_amount?: string | number;
  concession?: string | number;
  net_payable?: string | number;
  amount_paid: string | number;
  due_amount: string | number;
  legacy_snapshot_mismatch?: boolean;
  student_id?: number;
  branch?: string;
  date?: string;
  payment_date?: string;
  created_at?: string | null;
  created_date?: string;
  created_time?: string;
}

export interface CanonicalReceiptResponse {
  receipt_no?: string;
  receiptNo?: string;
  student_id?: number;
  student_name?: string;
  studentName?: string;
  admission_no?: string;
  admissionNo?: string;
  fatherName?: string;
  fatherPhone?: string | number;
  branch?: string;
  class?: string;
  className?: string;
  section?: string;
  academic_year?: string;
  date?: string;
  payment_date?: string;
  paymentDate?: string;
  time?: string;
  created_at?: string | null;
  created_date?: string;
  created_time?: string;
  mode?: string;
  paymentMode?: string;
  note?: string;
  paymentNote?: string;
  collected_by?: string;

  // External & internal transaction references (Phase 2 split)
  receipt_transaction_id?: number | null;
  external_transaction_reference?: string | null;
  external_transaction_description?: string | null;
  transaction_id?: string;
  transactionId?: string;
  cheque_no?: string;
  chequeNo?: string;
  bank_name?: string;
  bankName?: string;
  cheque_date?: string | null;
  chequeDate?: string | null;

  // Legacy numeric root sums (kept non-null for compatibility)
  amount?: number;
  concession?: number;
  payable?: number;
  paid?: number;
  due?: number;
  gross_amount?: number;
  net_payable?: number;
  amount_paid?: number;
  due_amount?: number;
  fee_type_str?: string;

  // Canonical Gate 1A consolidated obligation fields (null if snapshot conflict)
  consolidated_gross_amount?: number | null;
  consolidated_concession?: number | null;
  consolidated_net_payable?: number | null;
  consolidated_due_amount?: number | null;
  has_obligation_snapshot_conflict?: boolean;
  obligation_conflict_reasons?: string[];
  previously_paid?: number | null;
  cumulative_paid?: number | null;
  is_prior_paid_estimated?: boolean;
  prior_paid_estimation_method?: string;
  has_ambiguous_installment_match?: boolean;
  has_duplicate_installment_lines_in_receipt?: boolean;

  items?: ReceiptLineItem[];
  line_items?: ReceiptLineItem[];
}

export interface FeeReceiptModalData {
  studentName: string;
  fatherName: string;
  fatherPhone: string | number;
  admissionNo: string;
  branch: string;
  className: string;
  receiptNo: string;
  paymentDate: string;
  paymentMode: string;
  paymentNote: string;
  chequeNo?: string;
  bankName?: string;
  chequeDate?: string;
  receiptTransactionId?: number | null;
  externalTransactionReference?: string;
  items: { title: string; payable: number }[];
  // Legacy non-null numbers
  amount: number;
  concession: number;
  payable: number;
  paid: number;
  due: number;
  // Canonical Gate 1A receipt fields
  consolidatedGross?: number | null;
  consolidatedConcession?: number | null;
  consolidatedNetPayable?: number | null;
  consolidatedDue?: number | null;
  hasObligationSnapshotConflict?: boolean;
  obligationConflictReasons?: string[];
  previouslyPaid?: number | null;
  cumulativePaid?: number | null;
  isPriorPaidEstimated?: boolean;
  priorPaidEstimationMethod?: string;
  hasDuplicateInstallmentLines?: boolean;
}

export interface PaymentAllocationInput {
  student_fee_id: number;
  amount: string | number;
  concession_amount?: string | number;
}
