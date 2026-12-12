import assert from 'node:assert/strict';
import {
  buildReceiptDataFromApi,
  formatCurrencyINR,
  generateIdempotencyKey,
  getInstallmentBadge,
  getReceiptDisplayAmounts,
  getReceiptLineOpeningAmount,
  getReceiptProgressiveTotals,
  normalizePaymentAllocations,
  summarizeStudentInstallments,
} from '../feeCalculations.ts';
import type { CanonicalReceiptResponse, InstallmentReadView } from '../../types/fee.ts';

// 1. 100% concession installment must count 0 cash collected and 0 due
const fullConcInst: InstallmentReadView = {
  sr: 1,
  student_fee_id: 10,
  fee_type_id: 1,
  title: 'June Fee',
  month: 'June Fee',
  status: 'Paid',
  payable: 3500,
  paid: true,
  paidAmount: 0,
  dueAmount: 0,
  concession: 3500,
  gross_fee: 3500,
  net_payable: 0,
  calculated_due_amount: 0,
  is_settled: true,
  is_paid_in_cash: false,
  settlement_reason: 'Full Concession',
  has_any_anomaly: false,
};

// 2. Partial payment installment must count partial paidAmount and remaining calculated_due_amount
const partialInst: InstallmentReadView = {
  sr: 2,
  student_fee_id: 11,
  fee_type_id: 1,
  title: 'July Fee',
  month: 'July Fee',
  status: 'Partial',
  payable: 3500,
  paid: false,
  paidAmount: 1000,
  dueAmount: 1500,
  concession: 500,
  gross_fee: 3500,
  net_payable: 3000,
  calculated_due_amount: 2000,
  is_settled: false,
  is_paid_in_cash: true,
  has_any_anomaly: false,
};

const summary = summarizeStudentInstallments([fullConcInst, partialInst]);
assert.equal(summary.totalPaids, 1000, 'Full concession must not be counted as cash paid');
assert.equal(summary.totalDue, 2000, 'Due must use calculated_due_amount, not gross payable');
assert.equal(summary.currentDue, 2000);
assert.equal(getInstallmentBadge(fullConcInst).label, 'Settled (Concession)');

// 3. Conflicting receipt snapshots must return null consolidated values and never crash formatter
const conflictedReceipt: CanonicalReceiptResponse = {
  receiptNo: '015',
  amount: 5500,
  concession: 0,
  payable: 5500,
  paid: 1500,
  due: 4000,
  consolidated_gross_amount: null,
  consolidated_concession: null,
  consolidated_net_payable: null,
  consolidated_due_amount: null,
  has_obligation_snapshot_conflict: true,
  obligation_conflict_reasons: ['CONFLICTING_OBLIGATION_SNAPSHOTS_IN_RECEIPT'],
};

const disp = getReceiptDisplayAmounts(conflictedReceipt);
assert.equal(disp.hasConflict, true);
assert.equal(disp.gross, null);
assert.equal(disp.netPayable, null);
assert.equal(disp.paid, 1500);
assert.equal(formatCurrencyINR(disp.netPayable), 'Unavailable (Conflict)');

const modalData = buildReceiptDataFromApi(conflictedReceipt, [{ title: 'Tuition Fee June Fee', payable: 3500 }], '015');
assert.equal(modalData.hasObligationSnapshotConflict, true);
assert.equal(modalData.consolidatedNetPayable, null);
assert.equal(modalData.paid, 1500);

// 4. Duplicate student_fee_id allocations normalized & sorted with 2-decimal string serialization
const normalized = normalizePaymentAllocations([
  { student_fee_id: 22, amount: 500, concession_amount: 0 },
  { student_fee_id: 10, amount: 1000, concession_amount: 200 },
  { student_fee_id: 10, amount: 250.5, concession_amount: 50 },
]);
assert.deepEqual(normalized, [
  { student_fee_id: 10, amount: '1250.50', concession_amount: '250.00' },
  { student_fee_id: 22, amount: '500.00', concession_amount: '0.00' },
]);

// 5. Idempotency key generates unique non-empty strings
const k1 = generateIdempotencyKey();
const k2 = generateIdempotencyKey();
assert.ok(k1.length >= 16 && k1 !== k2);

// 6. Progressive 3-receipt partial payment & concession summary (10000 -> pay 3000 -> conc 1000 + pay 2000 -> pay 4000)
const r1 = getReceiptProgressiveTotals(
  buildReceiptDataFromApi(
    {
      receiptNo: 'R-1',
      amount: 10000,
      concession: 0,
      payable: 10000,
      paid: 3000,
      due: 7000,
      consolidated_gross_amount: 10000,
      consolidated_concession: 0,
      consolidated_net_payable: 10000,
      consolidated_due_amount: 7000,
    },
    [{ title: 'Tuition Fee - June Fee', payable: 10000 }],
    'R-1'
  )
);
assert.deepEqual(r1, { totalAmount: 10000, concession: 0, paid: 3000, due: 7000, hasConflict: false });

const r2 = getReceiptProgressiveTotals(
  buildReceiptDataFromApi(
    {
      receiptNo: 'R-2',
      amount: 10000,
      concession: 1000,
      payable: 9000,
      paid: 2000,
      due: 4000,
      consolidated_gross_amount: 10000,
      consolidated_concession: 1000,
      consolidated_net_payable: 9000,
      consolidated_due_amount: 4000,
    },
    [{ title: 'Tuition Fee - June Fee', payable: 7000 }],
    'R-2'
  )
);
assert.deepEqual(r2, { totalAmount: 7000, concession: 1000, paid: 2000, due: 4000, hasConflict: false });

const r3 = getReceiptProgressiveTotals(
  buildReceiptDataFromApi(
    {
      receiptNo: 'R-3',
      amount: 10000,
      concession: 0,
      payable: 9000,
      paid: 4000,
      due: 0,
      consolidated_gross_amount: 10000,
      consolidated_concession: 0,
      consolidated_net_payable: 9000,
      consolidated_due_amount: 0,
    },
    [{ title: 'Tuition Fee - June Fee', payable: 4000 }],
    'R-3'
  )
);
assert.deepEqual(r3, { totalAmount: 4000, concession: 0, paid: 4000, due: 0, hasConflict: false });

assert.equal(
  getReceiptLineOpeningAmount({ gross_amount: '17330.00', amount_paid: '4000.00', concession_amount: '0.00', due_amount: '670.00' }),
  4670
);

// #14: Missing net_payable returns null for totalNetPayable instead of partial sum
const partialSummary = summarizeStudentInstallments([
  { gross_fee: 300, concession: 0, net_payable: 300, paidAmount: 0, calculated_due_amount: 300 } as any,
  { gross_fee: 200, concession: 0, paidAmount: 0, calculated_due_amount: 200 } as any,
]);
assert.equal(partialSummary.totalNetPayable, null);

// #15, #17, #19: Exact ROUND_HALF_UP, merge-before-round, and malformed concession rejection
const halfUp = normalizePaymentAllocations([{ student_fee_id: 1, amount: '1.005', concession_amount: '' }]);
assert.deepEqual(halfUp, [{ student_fee_id: 1, amount: '1.01', concession_amount: '0.00' }]);

const merged = normalizePaymentAllocations([
  { student_fee_id: 2, amount: '0.125', concession_amount: '0.125' },
  { student_fee_id: 2, amount: '0.125', concession_amount: '0.125' },
]);
assert.deepEqual(merged, [{ student_fee_id: 2, amount: '0.25', concession_amount: '0.25' }]);

assert.throws(() =>
  normalizePaymentAllocations([{ student_fee_id: 1, amount: '500.00', concession_amount: 'abc' }])
);

// #16: buildReceiptDataFromApi reads amount_paid and line_items aliases
const modalAlias = buildReceiptDataFromApi(
  {
    receiptNo: 'R-ALIAS',
    amount_paid: 500,
    line_items: [{ amount_paid: 500, gross_amount: 500, concession_amount: 0, due_amount: 0 }],
  } as any,
  [{ title: 'Tuition Fee', payable: 500 }],
  'R-ALIAS'
);
assert.equal(modalAlias.paid, 500);

// #18: Pending badge uses canonical view.balanceStatus when stored status is stale 'Paid'
const pendingBadge = getInstallmentBadge({
  gross_fee: 100,
  concession: 0,
  paidAmount: 0,
  calculated_due_amount: 100,
  status: 'Paid',
  balance_status: 'Pending',
  is_settled: false,
  is_paid_in_cash: false,
} as any);
assert.deepEqual(pendingBadge, { label: 'Pending', tone: 'pending' });

console.log('ALL GATE 2A FRONTEND CONTRACT TESTS PASSED');
