import type {
  CanonicalReceiptResponse,
  FeeReceiptModalData,
  InstallmentReadView,
  PaymentAllocationInput,
} from '../types/fee';

/**
 * Display-only financial helpers for Phase 2 Gate 2A.
 * Never invent authoritative balances when backend canonical fields conflict.
 */

export function toNumericOrNull(val: unknown): number | null {
  if (val === null || val === undefined || val === '') return null;
  const n = typeof val === 'number' ? val : Number(val);
  return Number.isFinite(n) ? n : null;
}

export function formatCurrencyINR(
  value: number | string | null | undefined,
  unavailableLabel = 'Unavailable (Conflict)'
): string {
  const num = toNumericOrNull(value);
  if (num === null) return unavailableLabel;
  return `₹${num.toLocaleString('en-IN')}`;
}

export function formatMoney(value: number | string | null | undefined): string {
  const num = toNumericOrNull(value);
  if (num === null) return '0.00';
  return num.toFixed(2);
}

export function getInstallmentView(inst: InstallmentReadView) {
  const grossFee = toNumericOrNull(inst.gross_fee) ?? toNumericOrNull(inst.payable) ?? 0;
  const concession = toNumericOrNull(inst.concession) ?? 0;
  const paidAmount = toNumericOrNull(inst.paidAmount) ?? 0;
  const hasCalculatedDue = toNumericOrNull(inst.calculated_due_amount) !== null;
  const calculatedDue =
    toNumericOrNull(inst.calculated_due_amount) ?? toNumericOrNull(inst.dueAmount) ?? 0;
  const netPayable = toNumericOrNull(inst.net_payable);
  const isSettled =
    typeof inst.is_settled === 'boolean' ? inst.is_settled : Boolean(inst.paid) && calculatedDue <= 0;
  const isPaidInCash =
    typeof inst.is_paid_in_cash === 'boolean' ? inst.is_paid_in_cash : paidAmount > 0;
  const hasBalanceDiscrepancy = Boolean(inst.has_balance_discrepancy);
  const hasAnyAnomaly = Boolean(inst.has_any_anomaly) || hasBalanceDiscrepancy;

  return {
    grossFee,
    concession,
    netPayable,
    paidAmount,
    calculatedDue,
    hasCalculatedDue,
    isSettled,
    isPaidInCash,
    hasBalanceDiscrepancy,
    hasAnyAnomaly,
    balanceStatus: inst.balance_status || inst.status || 'Pending',
    settlementReason: inst.settlement_reason || '',
  };
}

export function getInstallmentBadge(inst: InstallmentReadView): {
  label: string;
  tone: 'settled' | 'partial' | 'discrepancy' | 'pending';
} {
  const view = getInstallmentView(inst);
  if (view.hasBalanceDiscrepancy || view.balanceStatus === 'Discrepancy') {
    return { label: 'Discrepancy', tone: 'discrepancy' };
  }
  if (view.isSettled) {
    if (!view.isPaidInCash && view.settlementReason === 'Full Concession') {
      return { label: 'Settled (Concession)', tone: 'settled' };
    }
    return { label: 'Paid', tone: 'settled' };
  }
  if (view.isPaidInCash) {
    return { label: 'Partial', tone: 'partial' };
  }
  return { label: inst.status || 'Pending', tone: 'pending' };
}

export function summarizeStudentInstallments(installments: InstallmentReadView[]) {
  if (!installments || installments.length === 0) {
    return {
      totalPaids: 0,
      totalDue: 0,
      currentDue: 0,
      totalGross: 0,
      totalConcession: 0,
      totalNetPayable: 0,
      hasAnyAnomaly: false,
      hasBalanceDiscrepancy: false,
    };
  }

  let totalPaids = 0;
  let totalDue = 0;
  let totalGross = 0;
  let totalConcession = 0;
  let totalNetPayable = 0;
  let currentDue: number | null = null;
  let hasAnyAnomaly = false;
  let hasBalanceDiscrepancy = false;

  for (const inst of installments) {
    const v = getInstallmentView(inst);
    totalPaids += v.paidAmount;
    totalDue += v.calculatedDue;
    totalGross += v.grossFee;
    totalConcession += v.concession;
    if (v.netPayable !== null) {
      totalNetPayable += v.netPayable;
    }
    if (v.hasAnyAnomaly) hasAnyAnomaly = true;
    if (v.hasBalanceDiscrepancy) hasBalanceDiscrepancy = true;

    if (!v.isSettled && v.calculatedDue > 0 && currentDue === null) {
      currentDue = v.calculatedDue;
    }
  }

  const r2 = (n: number) => Math.round(n * 100) / 100;

  return {
    totalPaids: r2(totalPaids),
    totalDue: r2(totalDue),
    currentDue: r2(currentDue ?? 0),
    totalGross: r2(totalGross),
    totalConcession: r2(totalConcession),
    totalNetPayable: r2(totalNetPayable),
    hasAnyAnomaly,
    hasBalanceDiscrepancy,
  };
}

export function getReceiptDisplayAmounts(r: CanonicalReceiptResponse) {
  const hasConflict = Boolean(r.has_obligation_snapshot_conflict);
  const hasDuplicates = Boolean(r.has_duplicate_installment_lines_in_receipt);

  const gross = hasConflict
    ? null
    : (r.consolidated_gross_amount !== undefined
        ? r.consolidated_gross_amount
        : toNumericOrNull(r.gross_amount ?? r.amount));
  const concession = hasConflict
    ? null
    : (r.consolidated_concession !== undefined
        ? r.consolidated_concession
        : toNumericOrNull(r.concession));
  const netPayable = hasConflict
    ? null
    : (r.consolidated_net_payable !== undefined
        ? r.consolidated_net_payable
        : toNumericOrNull(r.net_payable ?? r.payable));
  const paid = toNumericOrNull(r.amount_paid ?? r.paid ?? r.amount) ?? 0;
  const due = hasConflict
    ? null
    : (r.consolidated_due_amount !== undefined
        ? r.consolidated_due_amount
        : toNumericOrNull(r.due_amount ?? r.due));

  return {
    gross,
    concession,
    netPayable,
    paid,
    due,
    hasConflict,
    hasDuplicates,
    conflictReasons: r.obligation_conflict_reasons || [],
  };
}

/**
 * Progressive per-receipt summary:
 * Total Amount (opening balance before this receipt) - Concession - Paid Amount = Balance Due.
 */
export function getReceiptProgressiveTotals(data: FeeReceiptModalData) {
  const hasConflict = Boolean(data.hasObligationSnapshotConflict);
  const paid = Math.round((toNumericOrNull(data.paid) ?? 0) * 100) / 100;
  if (hasConflict) {
    return {
      totalAmount: null,
      concession: null,
      paid,
      due: null,
      hasConflict: true,
    };
  }

  const concession =
    Math.round(
      ((data.consolidatedConcession !== undefined && data.consolidatedConcession !== null
        ? data.consolidatedConcession
        : toNumericOrNull(data.concession) ?? 0) * 100)
    ) / 100;
  const due =
    Math.round(
      ((data.consolidatedDue !== undefined && data.consolidatedDue !== null
        ? data.consolidatedDue
        : toNumericOrNull(data.due) ?? 0) * 100)
    ) / 100;
  const totalAmount = Math.round((due + paid + concession) * 100) / 100;

  return {
    totalAmount,
    concession,
    paid,
    due,
    hasConflict: false,
  };
}

export function getReceiptLineOpeningAmount(
  item: {
    gross_amount?: string | number;
    amount_paid?: string | number;
    concession_amount?: string | number;
    concession?: string | number;
    due_amount?: string | number;
  },
  receipt?: Pick<
    CanonicalReceiptResponse,
    'has_obligation_snapshot_conflict' | 'has_duplicate_installment_lines_in_receipt'
  >
): number {
  if (receipt?.has_obligation_snapshot_conflict || receipt?.has_duplicate_installment_lines_in_receipt) {
    return toNumericOrNull(item.gross_amount ?? item.amount_paid) ?? 0;
  }
  const due = toNumericOrNull(item.due_amount);
  const paid = toNumericOrNull(item.amount_paid);
  if (due === null || paid === null) {
    return toNumericOrNull(item.gross_amount ?? item.amount_paid) ?? 0;
  }
  const conc = toNumericOrNull(item.concession_amount ?? item.concession) ?? 0;
  return Math.round((due + paid + conc) * 100) / 100;
}

export function buildReceiptDataFromApi(
  apiData: CanonicalReceiptResponse,
  groupedItems: { title: string; payable: number }[],
  receiptNoFallback: string
): FeeReceiptModalData {
  const legacyPaid =
    toNumericOrNull(apiData.paid) ??
    (apiData.items || []).reduce((s, p) => s + (toNumericOrNull(p.amount_paid) ?? 0), 0);
  const legacyConc =
    toNumericOrNull(apiData.concession) ??
    (apiData.items || []).reduce((s, p) => s + (toNumericOrNull(p.concession_amount) ?? 0), 0);
  const legacyGross =
    toNumericOrNull(apiData.amount) ??
    (apiData.items || []).reduce((s, p) => s + (toNumericOrNull(p.gross_amount) ?? 0), 0);
  const legacyPayable = toNumericOrNull(apiData.payable) ?? Math.max(0, legacyGross - legacyConc);
  const legacyDue =
    toNumericOrNull(apiData.due) ??
    (apiData.items || []).reduce((s, p) => s + (toNumericOrNull(p.due_amount) ?? 0), 0);

  return {
    studentName: apiData.studentName || apiData.student_name || '',
    fatherName: apiData.fatherName || '',
    fatherPhone: apiData.fatherPhone || '',
    admissionNo: apiData.admissionNo || apiData.admission_no || '',
    branch: apiData.branch || '',
    className: apiData.className || apiData.class || '',
    receiptNo: apiData.receiptNo || apiData.receipt_no || receiptNoFallback,
    paymentDate: apiData.paymentDate || apiData.payment_date || apiData.date || '',
    paymentMode: apiData.paymentMode || apiData.mode || '',
    paymentNote: apiData.paymentNote || apiData.note || '',
    chequeNo: apiData.chequeNo || apiData.cheque_no,
    bankName: apiData.bankName || apiData.bank_name,
    chequeDate: (apiData.chequeDate || apiData.cheque_date || undefined) ?? undefined,
    receiptTransactionId: apiData.receipt_transaction_id ?? null,
    externalTransactionReference:
      apiData.external_transaction_reference || apiData.transactionId || apiData.transaction_id || '',
    items: groupedItems,
    amount: legacyGross,
    concession: legacyConc,
    payable: legacyPayable,
    paid: legacyPaid,
    due: legacyDue,
    consolidatedGross: apiData.consolidated_gross_amount,
    consolidatedConcession: apiData.consolidated_concession,
    consolidatedNetPayable: apiData.consolidated_net_payable,
    consolidatedDue: apiData.consolidated_due_amount,
    hasObligationSnapshotConflict: Boolean(apiData.has_obligation_snapshot_conflict),
    obligationConflictReasons: apiData.obligation_conflict_reasons || [],
    previouslyPaid: apiData.previously_paid ?? null,
    cumulativePaid: apiData.cumulative_paid ?? null,
    isPriorPaidEstimated: apiData.is_prior_paid_estimated,
    priorPaidEstimationMethod: apiData.prior_paid_estimation_method,
    hasDuplicateInstallmentLines: Boolean(apiData.has_duplicate_installment_lines_in_receipt),
  };
}

/**
 * Combine any duplicate student_fee_id allocations cleanly before submission
 * and serialize decimal amounts as 2-decimal strings.
 */
export function normalizePaymentAllocations(
  allocations: PaymentAllocationInput[]
): { student_fee_id: number; amount: string; concession_amount: string }[] {
  const byId = new Map<number, { amount: number; concession: number }>();

  for (const a of allocations) {
    const id = Number(a.student_fee_id);
    if (!Number.isFinite(id) || id <= 0) continue;
    const amt = toNumericOrNull(a.amount) ?? 0;
    const conc = toNumericOrNull(a.concession_amount) ?? 0;
    const prev = byId.get(id) || { amount: 0, concession: 0 };
    byId.set(id, {
      amount: Math.round((prev.amount + amt) * 100) / 100,
      concession: Math.round((prev.concession + conc) * 100) / 100,
    });
  }

  return Array.from(byId.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([student_fee_id, sums]) => ({
      student_fee_id,
      amount: sums.amount.toFixed(2),
      concession_amount: sums.concession.toFixed(2),
    }));
}

export function generateIdempotencyKey(): string {
  if (typeof globalThis.crypto !== 'undefined' && typeof globalThis.crypto.randomUUID === 'function') {
    return globalThis.crypto.randomUUID();
  }
  const rnd = () => Math.floor((1 + Math.random()) * 0x10000).toString(16).substring(1);
  return `${rnd()}${rnd()}-${rnd()}-4${rnd().slice(1)}-${rnd()}-${rnd()}${rnd()}${rnd()}`;
}
