import React, { useEffect, useRef, useState } from 'react';
import api from '../api';
import { formatCurrencyINR } from '../utils/feeCalculations';

interface ConcessionApprovalRow {
    id: number;
    student_id: number;
    student_fee_id: number;
    branch: string;
    academic_year: string;
    student_name: string;
    admission_no: string;
    class_name: string;
    section: string;
    installment_title: string;
    concession_title: string;
    requested_amount: number;
    approved_amount?: number | null;
    status: 'Pending' | 'Approved' | 'Rejected';
    remarks?: string;
    rejection_reason?: string;
    requested_by_name?: string;
    requested_at?: string | null;
    approved_by_name?: string;
    approved_at?: string | null;
    total_fee: number;
    paid_amount: number;
    current_concession: number;
    remaining_due: number;
    after_approval_due: number;
    sf_status: string;
    student_document_id?: number | null;
    document_type_name?: string;
    document_file_name?: string;
}

const ApproveConcession: React.FC = () => {
    const [requests, setRequests] = useState<ConcessionApprovalRow[]>([]);
    const [statusFilter, setStatusFilter] = useState<'Pending' | 'Approved' | 'Rejected' | 'All'>('Pending');
    const [searchTerm, setSearchTerm] = useState('');
    const [loading, setLoading] = useState(false);
    const [actionId, setActionId] = useState<number | null>(null);
    const [message, setMessage] = useState('');
    const [isError, setIsError] = useState(false);

    // Optional approve/reject modal state
    const [approveTarget, setApproveTarget] = useState<ConcessionApprovalRow | null>(null);
    const [approveAmountInput, setApproveAmountInput] = useState('');
    const [approveRemarks, setApproveRemarks] = useState('');

    const [rejectTarget, setRejectTarget] = useState<ConcessionApprovalRow | null>(null);
    const [rejectReason, setRejectReason] = useState('');
    const fetchSeqRef = useRef(0);

    const fetchRequests = async () => {
        const reqSeq = ++fetchSeqRef.current;
        setLoading(true);
        try {
            const globalBranch = localStorage.getItem('currentBranch') || 'All';
            const branchParam =
                globalBranch === 'All Branches' || globalBranch === 'All' ? 'All' : globalBranch;
            const res = await api.get('/concessions/requests', {
                params: {
                    status: statusFilter,
                    branch: branchParam,
                    search: searchTerm.trim() || undefined,
                },
            });
            if (reqSeq !== fetchSeqRef.current) return;
            setRequests(res.data?.requests || []);
        } catch (err: any) {
            if (reqSeq !== fetchSeqRef.current) return;
            setIsError(true);
            setMessage(err.response?.data?.error || 'Failed to load concession requests.');
        } finally {
            if (reqSeq === fetchSeqRef.current) {
                setLoading(false);
            }
        }
    };

    useEffect(() => {
        fetchRequests();
    }, [statusFilter]);

    const openApproveModal = (row: ConcessionApprovalRow) => {
        setApproveTarget(row);
        const maxAllowed = Math.max(0, row.remaining_due);
        const suggested = Math.min(row.requested_amount, maxAllowed > 0 ? maxAllowed : row.requested_amount);
        setApproveAmountInput(String(suggested));
        setApproveRemarks('');
    };

    const handleConfirmApprove = async () => {
        if (!approveTarget) return;
        const amt = Number(approveAmountInput);
        if (!Number.isFinite(amt) || amt <= 0) {
            alert('Please enter a valid positive approved concession amount.');
            return;
        }
        const targetId = approveTarget.id;
        setActionId(targetId);
        setMessage('');
        setIsError(false);
        try {
            const res = await api.post(`/concessions/requests/${targetId}/approve`, {
                approved_amount: amt.toFixed(2),
                remarks: approveRemarks.trim() || undefined,
            });
            setMessage(res.data?.message || 'Concession request approved.');
            setApproveTarget((prev) => (prev?.id === targetId ? null : prev));
            await fetchRequests();
        } catch (err: any) {
            setIsError(true);
            setMessage(err.response?.data?.error || 'Failed to approve concession request.');
        } finally {
            setActionId((prev) => (prev === targetId ? null : prev));
        }
    };

    const handleConfirmReject = async () => {
        if (!rejectTarget) return;
        if (!rejectReason.trim()) {
            alert('Please enter a rejection reason.');
            return;
        }
        const targetId = rejectTarget.id;
        setActionId(targetId);
        setMessage('');
        setIsError(false);
        try {
            const res = await api.post(`/concessions/requests/${targetId}/reject`, {
                rejection_reason: rejectReason.trim(),
            });
            setMessage(res.data?.message || 'Concession request rejected.');
            setRejectTarget((prev) => {
                if (prev?.id === targetId) {
                    setRejectReason('');
                    return null;
                }
                return prev;
            });
            await fetchRequests();
        } catch (err: any) {
            setIsError(true);
            setMessage(err.response?.data?.error || 'Failed to reject concession request.');
        } finally {
            setActionId((prev) => (prev === targetId ? null : prev));
        }
    };

    const handleViewProof = async (docId: number) => {
        try {
            const res = await api.get(`/documents/download/${docId}?inline=1`, {
                responseType: 'blob',
            });
            const blobUrl = URL.createObjectURL(res.data);
            window.open(blobUrl, '_blank', 'noopener,noreferrer');
            setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
        } catch (err: any) {
            alert(err.response?.data?.message || 'Could not load proof document.');
        }
    };

    const filteredRows = requests.filter((r) => {
        if (!searchTerm.trim()) return true;
        const q = searchTerm.trim().toLowerCase();
        return (
            r.student_name.toLowerCase().includes(q) ||
            r.admission_no.toLowerCase().includes(q) ||
            r.concession_title.toLowerCase().includes(q) ||
            r.installment_title.toLowerCase().includes(q)
        );
    });

    const pendingCount = filteredRows.filter((r) => r.status === 'Pending').length;
    const pendingTotal = filteredRows
        .filter((r) => r.status === 'Pending')
        .reduce((s, r) => s + Number(r.requested_amount || 0), 0);
    const approvedTotal = filteredRows
        .filter((r) => r.status === 'Approved')
        .reduce((s, r) => s + Number(r.approved_amount ?? r.requested_amount ?? 0), 0);

    return (
        <div className="p-6 max-md:p-0 bg-gray-50 min-h-screen">
            <div className="max-w-7xl mx-auto space-y-6 max-md:space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-4">
                    <div>
                        <h2 className="text-2xl max-md:text-xl font-bold text-gray-800 flex items-center">
                            <span className="text-violet-600 mr-2">₹</span> Approve Student Concessions
                        </h2>
                        <p className="text-sm text-gray-500 mt-0.5">
                            Admin / Director review queue for Accountant-raised concession requests. Approving updates the student&apos;s concession and due balance atomically.
                        </p>
                    </div>
                    <button
                        onClick={fetchRequests}
                        className="px-4 py-2 bg-white border border-gray-300 rounded-md text-sm font-medium text-gray-700 hover:bg-gray-50"
                    >
                        Refresh
                    </button>
                </div>

                {/* Summary Cards */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <div className="bg-white rounded-lg border p-4 shadow-sm">
                        <p className="text-xs font-medium text-gray-500 uppercase">Pending Requests</p>
                        <p className="text-2xl font-bold text-blue-700 mt-1">{pendingCount}</p>
                    </div>
                    <div className="bg-white rounded-lg border p-4 shadow-sm">
                        <p className="text-xs font-medium text-gray-500 uppercase">Pending Request Amount</p>
                        <p className="text-2xl font-bold text-amber-700 mt-1">{formatCurrencyINR(pendingTotal)}</p>
                    </div>
                    <div className="bg-white rounded-lg border p-4 shadow-sm">
                        <p className="text-xs font-medium text-gray-500 uppercase">Approved Amount (Filtered)</p>
                        <p className="text-2xl font-bold text-green-700 mt-1">{formatCurrencyINR(approvedTotal)}</p>
                    </div>
                </div>

                {/* Filter Bar */}
                <div className="bg-white rounded-lg border p-4 shadow-sm flex flex-wrap items-center justify-between gap-4">
                    <div className="flex flex-wrap gap-2">
                        {(['Pending', 'Approved', 'Rejected', 'All'] as const).map((tab) => (
                            <button
                                key={tab}
                                onClick={() => setStatusFilter(tab)}
                                className={`px-4 py-1.5 rounded-md text-sm font-medium transition-colors ${
                                    statusFilter === tab
                                        ? 'bg-violet-600 text-white'
                                        : 'bg-gray-100 text-gray-700 hover:bg-gray-200'
                                }`}
                            >
                                {tab}
                            </button>
                        ))}
                    </div>
                    <div className="flex items-center gap-2">
                        <input
                            type="text"
                            value={searchTerm}
                            onChange={(e) => setSearchTerm(e.target.value)}
                            placeholder="Search student, adm no, category..."
                            className="border rounded-md px-3 py-1.5 text-sm w-64 focus:outline-none focus:ring-1 focus:ring-violet-500"
                        />
                    </div>
                </div>

                {message && (
                    <div
                        className={`rounded-md border px-4 py-2.5 text-sm font-medium ${
                            isError
                                ? 'border-red-300 bg-red-50 text-red-800'
                                : 'border-green-300 bg-green-50 text-green-800'
                        }`}
                    >
                        {message}
                    </div>
                )}

                {/* Mobile (< md): one card per request - same data and actions as the table */}
                <div className="md:hidden bg-white rounded-lg border shadow-sm divide-y">
                    {loading ? (
                        <div className="py-8 text-center text-sm text-gray-500">Loading concession requests...</div>
                    ) : filteredRows.length === 0 ? (
                        <div className="py-8 text-center text-sm text-gray-500">No concession requests found.</div>
                    ) : (
                        filteredRows.map((row) => {
                            const exceedsNow = row.status === 'Pending' && row.requested_amount > row.remaining_due;
                            return (
                                <div key={row.id} className="p-3 space-y-2 text-sm">
                                    <div className="flex items-start justify-between gap-2">
                                        <div className="min-w-0">
                                            <div className="font-medium text-gray-900">{row.student_name}</div>
                                            <div className="text-xs text-gray-500">
                                                {row.admission_no} · {row.class_name} {row.section || ''} · {row.branch}
                                            </div>
                                        </div>
                                        <span
                                            className={`px-2 py-0.5 rounded-full text-xs font-medium flex-shrink-0 ${
                                                row.status === 'Approved'
                                                    ? 'bg-green-100 text-green-800'
                                                    : row.status === 'Rejected'
                                                    ? 'bg-red-100 text-red-800'
                                                    : 'bg-blue-100 text-blue-800'
                                            }`}
                                        >
                                            {row.status}
                                        </span>
                                    </div>
                                    <div className="text-xs text-gray-700">
                                        {row.installment_title} · <span className="font-medium">{row.concession_title}</span>
                                    </div>
                                    <dl className="grid grid-cols-3 gap-x-2 gap-y-1.5 bg-gray-50 rounded p-2 text-xs">
                                        <div><dt className="text-gray-500">Total Fee</dt><dd className="text-gray-900">{formatCurrencyINR(row.total_fee)}</dd></div>
                                        <div><dt className="text-gray-500">Paid</dt><dd className="text-gray-900">{formatCurrencyINR(row.paid_amount)}</dd></div>
                                        <div><dt className="text-gray-500">Curr. Conc.</dt><dd className="text-gray-900">{formatCurrencyINR(row.current_concession)}</dd></div>
                                        <div><dt className="text-gray-500">Due Now</dt><dd className="font-semibold text-gray-900">{formatCurrencyINR(row.remaining_due)}</dd></div>
                                        <div>
                                            <dt className="text-violet-600">Requested</dt>
                                            <dd className="font-bold text-violet-700">{formatCurrencyINR(row.requested_amount)}</dd>
                                            {exceedsNow && <dd className="text-[10px] text-amber-700">(Exceeds live due)</dd>}
                                        </div>
                                        <div><dt className="text-gray-500">Due After Appr.</dt><dd className="text-gray-700">{formatCurrencyINR(row.after_approval_due)}</dd></div>
                                    </dl>
                                    <div className="text-xs text-gray-600">
                                        Raised by {row.requested_by_name || '-'}
                                        {row.requested_at ? ` · ${new Date(row.requested_at).toLocaleDateString('en-IN')}` : ''}
                                        {row.remarks ? <div className="text-gray-500 italic mt-0.5 break-words">{row.remarks}</div> : null}
                                        {row.status !== 'Pending' && row.approved_by_name && (
                                            <div className="text-[11px] text-gray-500 mt-0.5">{row.status} by {row.approved_by_name}</div>
                                        )}
                                        {row.rejection_reason && (
                                            <div className="text-[11px] text-red-600 mt-0.5">{row.rejection_reason}</div>
                                        )}
                                    </div>
                                    <div className="flex items-center gap-2">
                                        {row.student_document_id ? (
                                            <button
                                                type="button"
                                                onClick={() => handleViewProof(row.student_document_id!)}
                                                className="min-h-[40px] px-3 rounded border border-violet-200 text-xs font-medium text-violet-700"
                                                title={row.document_file_name || 'View Proof Document'}
                                            >
                                                View Proof{row.document_type_name ? ` (${row.document_type_name})` : ''}
                                            </button>
                                        ) : null}
                                        {row.status === 'Pending' ? (
                                            <div className="flex flex-1 justify-end gap-2">
                                                <button
                                                    onClick={() => openApproveModal(row)}
                                                    disabled={actionId === row.id}
                                                    className="min-h-[40px] px-4 bg-green-600 text-white rounded text-sm font-medium hover:bg-green-700 disabled:opacity-50"
                                                >
                                                    Approve
                                                </button>
                                                <button
                                                    onClick={() => {
                                                        setRejectTarget(row);
                                                        setRejectReason('');
                                                    }}
                                                    disabled={actionId === row.id}
                                                    className="min-h-[40px] px-4 bg-red-600 text-white rounded text-sm font-medium hover:bg-red-700 disabled:opacity-50"
                                                >
                                                    Reject
                                                </button>
                                            </div>
                                        ) : (
                                            <span className="flex-1 text-right text-xs text-gray-400">
                                                {row.approved_amount != null
                                                    ? `Approved: ${formatCurrencyINR(row.approved_amount)}`
                                                    : 'Closed'}
                                            </span>
                                        )}
                                    </div>
                                </div>
                            );
                        })
                    )}
                </div>

                {/* Requests Table */}
                <div className="bg-white rounded-lg border shadow-sm overflow-x-auto max-md:hidden">
                    <table className="min-w-full divide-y divide-gray-200 text-sm">
                        <thead className="bg-gray-50">
                            <tr>
                                <th className="px-3 py-2.5 text-left font-medium text-gray-500">Student</th>
                                <th className="px-3 py-2 text-left font-medium text-gray-500">Installment</th>
                                <th className="px-3 py-2 text-left font-medium text-gray-500">Category</th>
                                <th className="px-3 py-2 text-right font-medium text-gray-500">Total Fee</th>
                                <th className="px-3 py-2 text-right font-medium text-gray-500">Paid</th>
                                <th className="px-3 py-2 text-right font-medium text-gray-500">Curr. Conc.</th>
                                <th className="px-3 py-2 text-right font-medium text-gray-500">Due Now</th>
                                <th className="px-3 py-2 text-right font-medium text-violet-600">Requested</th>
                                <th className="px-3 py-2 text-right font-medium text-gray-500">Due After Appr.</th>
                                <th className="px-3 py-2 text-left font-medium text-gray-500">Raised By</th>
                                <th className="px-3 py-2 text-center font-medium text-gray-500">Status</th>
                                <th className="px-3 py-2 text-center font-medium text-gray-500">Actions</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-200 bg-white">
                            {loading ? (
                                <tr>
                                    <td colSpan={12} className="py-8 text-center text-gray-500">
                                        Loading concession requests...
                                    </td>
                                </tr>
                            ) : filteredRows.length === 0 ? (
                                <tr>
                                    <td colSpan={12} className="py-8 text-center text-gray-500">
                                        No concession requests found.
                                    </td>
                                </tr>
                            ) : (
                                filteredRows.map((row) => {
                                    const exceedsNow = row.status === 'Pending' && row.requested_amount > row.remaining_due;
                                    return (
                                        <tr key={row.id} className="hover:bg-gray-50">
                                            <td className="px-3 py-2.5">
                                                <div className="font-medium text-gray-900">{row.student_name}</div>
                                                <div className="text-xs text-gray-500">
                                                    {row.admission_no} · {row.class_name} {row.section || ''} · {row.branch}
                                                </div>
                                            </td>
                                            <td className="px-3 py-2.5 text-gray-800">{row.installment_title}</td>
                                            <td className="px-3 py-2.5 font-medium text-gray-800">{row.concession_title}</td>
                                            <td className="px-3 py-2.5 text-right">{formatCurrencyINR(row.total_fee)}</td>
                                            <td className="px-3 py-2.5 text-right">{formatCurrencyINR(row.paid_amount)}</td>
                                            <td className="px-3 py-2.5 text-right">{formatCurrencyINR(row.current_concession)}</td>
                                            <td className="px-3 py-2.5 text-right font-semibold">{formatCurrencyINR(row.remaining_due)}</td>
                                            <td className="px-3 py-2.5 text-right font-bold text-violet-700">
                                                {formatCurrencyINR(row.requested_amount)}
                                                {exceedsNow && (
                                                    <div className="text-[10px] text-amber-700 font-normal">
                                                        (Exceeds live due)
                                                    </div>
                                                )}
                                            </td>
                                            <td className="px-3 py-2.5 text-right text-gray-700">
                                                {formatCurrencyINR(row.after_approval_due)}
                                            </td>
                                            <td className="px-3 py-2.5 text-xs text-gray-600">
                                                <div>{row.requested_by_name || '-'}</div>
                                                <div className="text-gray-400">
                                                    {row.requested_at ? new Date(row.requested_at).toLocaleDateString('en-IN') : ''}
                                                </div>
                                                {row.remarks ? (
                                                    <div className="text-gray-500 italic mt-0.5 max-w-[160px] truncate" title={row.remarks}>
                                                        {row.remarks}
                                                    </div>
                                                ) : null}
                                                {row.student_document_id ? (
                                                    <button
                                                        type="button"
                                                        onClick={() => handleViewProof(row.student_document_id!)}
                                                        className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-violet-700 hover:text-violet-900 underline"
                                                        title={row.document_file_name || 'View Proof Document'}
                                                    >
                                                        View Proof{row.document_type_name ? ` (${row.document_type_name})` : ''}
                                                    </button>
                                                ) : null}
                                            </td>
                                            <td className="px-3 py-2.5 text-center">
                                                <span
                                                    className={`px-2 py-0.5 rounded-full text-xs font-medium ${
                                                        row.status === 'Approved'
                                                            ? 'bg-green-100 text-green-800'
                                                            : row.status === 'Rejected'
                                                            ? 'bg-red-100 text-red-800'
                                                            : 'bg-blue-100 text-blue-800'
                                                    }`}
                                                >
                                                    {row.status}
                                                </span>
                                                {row.status !== 'Pending' && row.approved_by_name && (
                                                    <div className="text-[11px] text-gray-500 mt-0.5">{row.approved_by_name}</div>
                                                )}
                                                {row.rejection_reason && (
                                                    <div className="text-[11px] text-red-600 mt-0.5">{row.rejection_reason}</div>
                                                )}
                                            </td>
                                            <td className="px-3 py-2.5 text-center whitespace-nowrap">
                                                {row.status === 'Pending' ? (
                                                    <div className="flex items-center justify-center gap-2">
                                                        <button
                                                            onClick={() => openApproveModal(row)}
                                                            disabled={actionId === row.id}
                                                            className="px-2.5 py-1 bg-green-600 text-white rounded text-xs font-medium hover:bg-green-700 disabled:opacity-50"
                                                        >
                                                            Approve
                                                        </button>
                                                        <button
                                                            onClick={() => {
                                                                setRejectTarget(row);
                                                                setRejectReason('');
                                                            }}
                                                            disabled={actionId === row.id}
                                                            className="px-2.5 py-1 bg-red-600 text-white rounded text-xs font-medium hover:bg-red-700 disabled:opacity-50"
                                                        >
                                                            Reject
                                                        </button>
                                                    </div>
                                                ) : (
                                                    <span className="text-xs text-gray-400">
                                                        {row.approved_amount != null
                                                            ? `Approved: ${formatCurrencyINR(row.approved_amount)}`
                                                            : 'Closed'}
                                                    </span>
                                                )}
                                            </td>
                                        </tr>
                                    );
                                })
                            )}
                        </tbody>
                    </table>
                </div>
            </div>

            {/* Approve Modal */}
            {approveTarget && (
                <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4 max-sm:p-0 max-sm:items-end">
                    <div className="bg-white rounded-lg max-sm:rounded-b-none shadow-xl max-w-md w-full p-6 max-sm:p-4 space-y-4 max-sm:max-h-[92dvh] max-sm:overflow-y-auto">
                        <h3 className="text-lg font-bold text-gray-800">Approve Concession Request</h3>
                        <div className="text-sm text-gray-600 space-y-1 bg-gray-50 p-3 rounded border">
                            <div><strong>Student:</strong> {approveTarget.student_name} ({approveTarget.admission_no})</div>
                            <div><strong>Installment:</strong> {approveTarget.installment_title}</div>
                            <div><strong>Category:</strong> {approveTarget.concession_title}</div>
                            <div>
                                <strong>Gross:</strong> {formatCurrencyINR(approveTarget.total_fee)} ·{' '}
                                <strong>Paid:</strong> {formatCurrencyINR(approveTarget.paid_amount)} ·{' '}
                                <strong>Due Now:</strong> {formatCurrencyINR(approveTarget.remaining_due)}
                            </div>
                            {approveTarget.student_document_id && (
                                <div className="pt-1">
                                    <button
                                        type="button"
                                        onClick={() => handleViewProof(approveTarget.student_document_id!)}
                                        className="text-xs font-semibold text-violet-700 hover:text-violet-900 underline"
                                    >
                                        View Proof Document ({approveTarget.document_type_name || approveTarget.document_file_name || 'Attachment'})
                                    </button>
                                </div>
                            )}
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Approved Concession Amount (₹)
                            </label>
                            <input
                                type="number"
                                min="0.01"
                                max={approveTarget.remaining_due}
                                step="any"
                                value={approveAmountInput}
                                onChange={(e) => setApproveAmountInput(e.target.value)}
                                className="w-full border rounded px-3 py-2 text-sm font-semibold focus:outline-none focus:ring-1 focus:ring-green-600"
                            />
                            <p className="text-xs text-gray-500 mt-1">
                                Remaining due allows up to {formatCurrencyINR(approveTarget.remaining_due)}.
                            </p>
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Approval Remarks (optional)
                            </label>
                            <input
                                type="text"
                                value={approveRemarks}
                                onChange={(e) => setApproveRemarks(e.target.value)}
                                className="w-full border rounded px-3 py-2 text-sm"
                                placeholder="Optional approval note..."
                            />
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <button
                                onClick={() => setApproveTarget(null)}
                                className="px-4 py-2 rounded border text-sm text-gray-700 hover:bg-gray-100"
                            >
                                Cancel
                            </button>
                            <button
                                onClick={handleConfirmApprove}
                                disabled={actionId === approveTarget.id}
                                className="px-4 py-2 rounded bg-green-600 text-white text-sm font-medium hover:bg-green-700 disabled:opacity-50"
                            >
                                {actionId === approveTarget.id ? 'Approving...' : 'Confirm Approve'}
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* Reject Modal */}
            {rejectTarget && (
                <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4 max-sm:p-0 max-sm:items-end">
                    <div className="bg-white rounded-lg max-sm:rounded-b-none shadow-xl max-w-md w-full p-6 max-sm:p-4 space-y-4 max-sm:max-h-[92dvh] max-sm:overflow-y-auto">
                        <h3 className="text-lg font-bold text-gray-800">Reject Concession Request</h3>
                        <div className="text-sm text-gray-600 bg-gray-50 p-3 rounded border">
                            <div><strong>Student:</strong> {rejectTarget.student_name} ({rejectTarget.admission_no})</div>
                            <div><strong>Installment:</strong> {rejectTarget.installment_title}</div>
                            <div><strong>Requested:</strong> {formatCurrencyINR(rejectTarget.requested_amount)} ({rejectTarget.concession_title})</div>
                            {rejectTarget.student_document_id && (
                                <div className="pt-1">
                                    <button
                                        type="button"
                                        onClick={() => handleViewProof(rejectTarget.student_document_id!)}
                                        className="text-xs font-semibold text-violet-700 hover:text-violet-900 underline"
                                    >
                                        View Proof Document ({rejectTarget.document_type_name || rejectTarget.document_file_name || 'Attachment'})
                                    </button>
                                </div>
                            )}
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Rejection Reason *
                            </label>
                            <textarea
                                rows={3}
                                value={rejectReason}
                                onChange={(e) => setRejectReason(e.target.value)}
                                className="w-full border rounded px-3 py-2 text-sm"
                                placeholder="Enter reason for rejecting this concession request..."
                            />
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <button
                                onClick={() => setRejectTarget(null)}
                                className="px-4 py-2 rounded border text-sm text-gray-700 hover:bg-gray-100"
                            >
                                Cancel
                            </button>
                            <button
                                onClick={handleConfirmReject}
                                disabled={actionId === rejectTarget.id}
                                className="px-4 py-2 rounded bg-red-600 text-white text-sm font-medium hover:bg-red-700 disabled:opacity-50"
                            >
                                {actionId === rejectTarget.id ? 'Rejecting...' : 'Confirm Reject'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};

export default ApproveConcession;
