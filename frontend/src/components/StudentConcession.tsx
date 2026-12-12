import React, { useState, useEffect, useRef } from 'react';
import api from '../api';
import type { InstallmentReadView } from '../types/fee';
import { formatCurrencyINR, getInstallmentView } from '../utils/feeCalculations';

interface ConcessionItem {
    fee_type_id: number;
    fee_type_name: string;
    percentage: number;
}

interface Concession {
    title: string;
    description: string;
    academic_year: string;
    is_percentage: boolean;
    items: ConcessionItem[];
}

interface Student {
    student_id: number;
    name: string;
    admNo: string;
    class: string;
    section: string;
}

interface ConcessionRequestRow {
    id: number;
    student_fee_id: number;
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
    student_document_id?: number | null;
    document_type_name?: string;
    document_file_name?: string;
}

interface DocumentTypeOption {
    id: number;
    code: string;
    name: string;
    is_active: boolean;
}

interface StudentDocumentOption {
    id: number;
    document_type_id: number;
    document_type_name: string;
    file_name: string;
    uploaded_at?: string | null;
}

type FeeInstallment = InstallmentReadView;

const StudentConcession: React.FC = () => {
    // Dropdown Data
    const [classes, setClasses] = useState<string[]>([]);
    const [sections, setSections] = useState<string[]>([]);
    const [students, setStudents] = useState<Student[]>([]);
    const [concessions, setConcessions] = useState<Concession[]>([]);

    // Selections
    const [selectedClass, setSelectedClass] = useState('');
    const [selectedSection, setSelectedSection] = useState('');
    const [selectedStudentId, setSelectedStudentId] = useState<number | null>(null);
    const [selectedConcessionTitle, setSelectedConcessionTitle] = useState('');
    const [searchTerm, setSearchTerm] = useState('');
    const [remarks, setRemarks] = useState('');

    // Data for Display
    const [installments, setInstallments] = useState<FeeInstallment[]>([]);
    const [selectedInstallmentIds, setSelectedInstallmentIds] = useState<number[]>([]);
    const [requestAmounts, setRequestAmounts] = useState<Record<number, string>>({});
    const [studentRequests, setStudentRequests] = useState<ConcessionRequestRow[]>([]);
    const [documentTypes, setDocumentTypes] = useState<DocumentTypeOption[]>([]);
    const [studentDocuments, setStudentDocuments] = useState<StudentDocumentOption[]>([]);
    const [selectedDocumentTypeId, setSelectedDocumentTypeId] = useState<number | ''>('');
    const [selectedDocumentId, setSelectedDocumentId] = useState<number | null>(null);
    const [proofFile, setProofFile] = useState<File | null>(null);
    const [replaceProof, setReplaceProof] = useState(false);

    const [loading, setLoading] = useState(false);
    const [message, setMessage] = useState('');
    const [isErrorMessage, setIsErrorMessage] = useState(false);

    useEffect(() => {
        fetchClasses();
        fetchConcessions();
        fetchDocumentTypes();
    }, []);

    const fetchDocumentTypes = async () => {
        try {
            const res = await api.get('/documents/types');
            const list: DocumentTypeOption[] = Array.isArray(res.data) ? res.data : [];
            setDocumentTypes(list.filter((d) => d.is_active !== false));
        } catch (error) {
            console.error("Error fetching document types:", error);
        }
    };

    const fetchClasses = async () => {
        try {
            const response = await api.get('/classes');
            const classNames: string[] = response.data.classes.map((c: any) => String(c.class_name));
            setClasses([...new Set(classNames)]);
        } catch (error) {
            console.error("Error fetching classes:", error);
        }
    };

    const fetchConcessions = async () => {
        try {
            const response = await api.get('/concessions');
            const globalYear = localStorage.getItem('academicYear') || '';
            const allConcessions: Concession[] = response.data.concessions || [];
            const filtered = globalYear
                ? allConcessions.filter((c) => c.academic_year === globalYear)
                : allConcessions;
            setConcessions(filtered);
        } catch (error) {
            console.error("Error fetching concessions:", error);
        }
    };

    useEffect(() => {
        if (!selectedClass) {
            setSections([]);
            return;
        }
        const fetchSections = async () => {
            try {
                const params = new URLSearchParams();
                params.append('class', selectedClass);
                const globalBranch = localStorage.getItem('currentBranch') || 'All';
                const branchParam = globalBranch === "All Branches" || globalBranch === "All" ? "All" : globalBranch;
                params.append('branch', branchParam);

                const response = await api.get(`/students?${params}`);
                const data = response.data;
                const allStudents: Student[] = Array.isArray(data) ? data : (data.students || []);
                const sec = [...new Set(allStudents.map((s) => s.section).filter(Boolean))].sort();
                setSections(sec);
            } catch (error) {
                console.error("Error fetching sections:", error);
            }
        };
        fetchSections();
    }, [selectedClass]);

    useEffect(() => {
        const fetchStudents = async () => {
            try {
                const params = new URLSearchParams();
                if (selectedClass) params.append('class', selectedClass);
                if (selectedSection) params.append('section', selectedSection);
                if (searchTerm) params.append('search', searchTerm);

                const globalBranch = localStorage.getItem('currentBranch') || 'All';
                const branchParam = globalBranch === "All Branches" || globalBranch === "All" ? "All" : globalBranch;
                params.append('branch', branchParam);

                const response = await api.get(`/students?${params}`);
                const data = response.data;
                setStudents(Array.isArray(data) ? data : (data.students || []));
            } catch (error) {
                console.error("Error fetching students:", error);
            }
        };
        fetchStudents();
    }, [selectedClass, selectedSection, searchTerm]);

    const activeStudentRef = useRef<number | null>(null);
    const loadSeqRef = useRef(0);

    const loadStudentFeeAndRequests = async (studentId: number) => {
        const reqSeq = ++loadSeqRef.current;
        try {
            const [detailsRes, reqRes, docsRes] = await Promise.all([
                api.get(`/fees/student-details/${studentId}`),
                api.get('/concessions/requests', {
                    params: { student_id: studentId, status: 'All' },
                }),
                api.get(`/documents/student/${studentId}`),
            ]);
            if (activeStudentRef.current !== studentId || reqSeq !== loadSeqRef.current) {
                return;
            }
            setInstallments(detailsRes.data.installments || []);
            setStudentRequests(reqRes.data.requests || []);
            const docs: StudentDocumentOption[] = Array.isArray(docsRes.data) ? docsRes.data : [];
            setStudentDocuments(docs);
            setSelectedDocumentTypeId((prevTypeId) => {
                const matchExisting = prevTypeId
                    ? docs.find((d) => d.document_type_id === Number(prevTypeId))
                    : docs[0];
                if (matchExisting) {
                    setSelectedDocumentId(matchExisting.id);
                    return matchExisting.document_type_id;
                }
                setSelectedDocumentId(null);
                return prevTypeId;
            });
        } catch (error: any) {
            console.error("Error fetching student installments/requests:", error);
            if (activeStudentRef.current === studentId && reqSeq === loadSeqRef.current) {
                setIsErrorMessage(true);
                setMessage(`Error loading student fee details: ${error.response?.data?.error || error.message}`);
            }
        }
    };

    useEffect(() => {
        activeStudentRef.current = selectedStudentId;
        if (!selectedStudentId) {
            setInstallments([]);
            setStudentRequests([]);
            setStudentDocuments([]);
            setSelectedDocumentId(null);
            setProofFile(null);
            setReplaceProof(false);
            setSelectedInstallmentIds([]);
            setRequestAmounts({});
            return;
        }
        setInstallments([]);
        setStudentRequests([]);
        setStudentDocuments([]);
        setSelectedDocumentId(null);
        setProofFile(null);
        setReplaceProof(false);
        setSelectedInstallmentIds([]);
        setRequestAmounts({});
        setIsErrorMessage(false);
        setMessage('');
        loadStudentFeeAndRequests(selectedStudentId);
    }, [selectedStudentId]);

    const getMaxRequestableForInstallment = (inst: FeeInstallment): number => {
        const view = getInstallmentView(inst);
        const alreadyPending = Number(inst.pending_concession_requested || 0);
        const avail = Math.max(0, view.calculatedDue - alreadyPending);
        return Math.round(avail * 100) / 100;
    };

    // Pre-fill suggested amounts when selecting a Concession Category, still fully editable by user
    useEffect(() => {
        if (!selectedConcessionTitle || installments.length === 0) {
            setRequestAmounts({});
            return;
        }
        const concession = concessions.find((c) => c.title === selectedConcessionTitle);
        const nextAmounts: Record<number, string> = {};

        installments.forEach((inst) => {
            if (!inst.student_fee_id) return;
            const maxReq = getMaxRequestableForInstallment(inst);
            if (maxReq <= 0) return;

            const rule = concession?.items.find((i) => i.fee_type_id === inst.fee_type_id);
            if (rule && concession) {
                const gross = getInstallmentView(inst).grossFee;
                const suggestedRaw = concession.is_percentage
                    ? gross * (rule.percentage / 100)
                    : Math.min(gross, rule.percentage);
                const clamped = Math.max(0, Math.min(maxReq, Math.round(suggestedRaw * 100) / 100));
                nextAmounts[inst.student_fee_id] = clamped > 0 ? String(clamped) : '0';
            } else {
                nextAmounts[inst.student_fee_id] = '0';
            }
        });
        setRequestAmounts(nextAmounts);
    }, [selectedConcessionTitle, installments, concessions]);

    const handleToggleInstallment = (id: number) => {
        setSelectedInstallmentIds((prev) =>
            prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
        );
    };

    const handleAmountChange = (sfId: number, rawValue: string, maxReq: number) => {
        if (rawValue === '') {
            setRequestAmounts((prev) => ({ ...prev, [sfId]: '' }));
            return;
        }
        const num = Number(rawValue);
        if (Number.isNaN(num) || num < 0) return;
        const clamped = num > maxReq ? String(maxReq) : rawValue;
        setRequestAmounts((prev) => ({ ...prev, [sfId]: clamped }));
        if (num > 0 && !selectedInstallmentIds.includes(sfId)) {
            setSelectedInstallmentIds((prev) => [...prev, sfId]);
        }
    };

    const eligibleInstallments = installments.filter(
        (inst) => inst.student_fee_id && getMaxRequestableForInstallment(inst) > 0
    );

    const handleSelectAll = (e: React.ChangeEvent<HTMLInputElement>) => {
        if (e.target.checked) {
            setSelectedInstallmentIds(eligibleInstallments.map((i) => i.student_fee_id!));
        } else {
            setSelectedInstallmentIds([]);
        }
    };

    const handleRaiseRequest = async () => {
        if (!selectedStudentId) {
            alert("Please select a student.");
            return;
        }
        if (!selectedConcessionTitle) {
            alert("Please select a Concession Category.");
            return;
        }
        if (selectedInstallmentIds.length === 0) {
            alert("Please select at least one Partial or Pending installment.");
            return;
        }

        const items: { student_fee_id: number; requested_amount: string }[] = [];
        for (const sfId of selectedInstallmentIds) {
            const inst = installments.find((i) => i.student_fee_id === sfId);
            const rawVal = requestAmounts[sfId] ?? '';
            const amt = Number(rawVal);
            if (!Number.isFinite(amt) || amt <= 0) {
                alert(`Please enter a valid positive concession amount for "${inst?.title || sfId}".`);
                return;
            }
            const maxReq = inst ? getMaxRequestableForInstallment(inst) : amt;
            if (amt > maxReq) {
                alert(`Requested amount ₹${amt} for "${inst?.title}" exceeds remaining eligible due ₹${maxReq}.`);
                return;
            }
            items.push({ student_fee_id: sfId, requested_amount: amt.toFixed(2) });
        }

        const existingDocForType = selectedDocumentTypeId
            ? studentDocuments.find((d) => d.document_type_id === Number(selectedDocumentTypeId))
            : null;
        if (!selectedDocumentTypeId) {
            alert("Please select a Proof Document Category.");
            return;
        }
        if (!existingDocForType && !proofFile) {
            alert("Please upload a proof document for the selected category before submitting.");
            return;
        }

        const totalRequested = items.reduce((s, x) => s + Number(x.requested_amount), 0);
        if (
            !window.confirm(
                `Raise Concession Request of ₹${totalRequested.toLocaleString('en-IN')} (${selectedConcessionTitle}) across ${items.length} installment(s) for Admin/Director approval?\n\nNote: Student due balance will update only after Admin/Director approves.`
            )
        ) {
            return;
        }

        const submittedStudentId = selectedStudentId;
        setLoading(true);
        setMessage('');
        setIsErrorMessage(false);
        try {
            let resolvedDocId: number | null = existingDocForType ? existingDocForType.id : selectedDocumentId;
            if (proofFile) {
                const formData = new FormData();
                formData.append('student_id', String(submittedStudentId));
                formData.append('document_type_id', String(selectedDocumentTypeId));
                formData.append('file', proofFile);
                const uploadRes = await api.post('/documents/upload', formData, {
                    headers: { 'Content-Type': 'multipart/form-data' },
                });
                resolvedDocId = uploadRes.data?.document_id ?? null;
            }

            const concession = concessions.find((c) => c.title === selectedConcessionTitle);
            const res = await api.post('/concessions/requests', {
                student_id: submittedStudentId,
                concession_title: selectedConcessionTitle,
                academic_year: concession?.academic_year || localStorage.getItem('academicYear') || '',
                remarks,
                items,
                student_document_id: resolvedDocId,
            });

            if (activeStudentRef.current === submittedStudentId) {
                setMessage(res.data?.message || "Concession request submitted for Admin/Director approval!");
                setIsErrorMessage(false);
                setSelectedInstallmentIds([]);
                setRemarks('');
                setProofFile(null);
                setReplaceProof(false);
                await loadStudentFeeAndRequests(submittedStudentId);
            }
        } catch (error: any) {
            console.error("Error raising concession request:", error);
            setIsErrorMessage(true);
            setMessage(`Error: ${error.response?.data?.error || error.message}`);
        } finally {
            setLoading(false);
        }
    };

    const selectedConcession = concessions.find((c) => c.title === selectedConcessionTitle);

    return (
        <div className="p-6 bg-gray-50 min-h-screen">
            <div className="max-w-7xl mx-auto space-y-6">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                        <h2 className="text-2xl font-bold text-gray-800 flex items-center">
                            <span className="text-violet-600 mr-2">₹</span> Set Student Concession Request
                        </h2>
                        <p className="text-sm text-gray-500 mt-0.5">
                            Select a Concession Category and enter the requested concession amount on Pending or Partial installments. Balances update once Admin/Director approves.
                        </p>
                    </div>
                </div>

                {/* Filters */}
                <div className="bg-white p-4 rounded-lg shadow border grid grid-cols-1 md:grid-cols-4 gap-4">
                    <input
                        type="text"
                        placeholder="Search Admission No / Name..."
                        className="border p-2 rounded"
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                    />
                    <select
                        className="border p-2 rounded"
                        value={selectedClass}
                        onChange={(e) => {
                            setSelectedClass(e.target.value);
                            setSelectedSection('');
                        }}
                    >
                        <option value="">Select Class</option>
                        {classes.map((c) => (
                            <option key={c} value={c}>{c}</option>
                        ))}
                    </select>
                    <select
                        className="border p-2 rounded"
                        value={selectedSection}
                        onChange={(e) => setSelectedSection(e.target.value)}
                    >
                        <option value="">Select Section</option>
                        {sections.map((s) => (
                            <option key={s} value={s}>{s}</option>
                        ))}
                    </select>
                    <select
                        className="border p-2 rounded"
                        value={selectedStudentId || ''}
                        onChange={(e) => setSelectedStudentId(Number(e.target.value) || null)}
                    >
                        <option value="">Select Student</option>
                        {students.map((s) => (
                            <option key={s.student_id} value={s.student_id}>
                                {s.name} ({s.admNo})
                            </option>
                        ))}
                    </select>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                    {/* Left: Concession Category */}
                    <div className="bg-white p-4 rounded-lg shadow border space-y-4">
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Select Concession Category *
                            </label>
                            <select
                                className="w-full border p-2 rounded focus:ring-violet-500 focus:border-violet-500"
                                value={selectedConcessionTitle}
                                onChange={(e) => setSelectedConcessionTitle(e.target.value)}
                            >
                                <option value="">-- Select Category --</option>
                                {concessions.map((c, idx) => (
                                    <option key={idx} value={c.title}>{c.title}</option>
                                ))}
                            </select>
                        </div>

                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Remarks / Request Note
                            </label>
                            <textarea
                                rows={3}
                                value={remarks}
                                onChange={(e) => setRemarks(e.target.value)}
                                placeholder="Optional reason for concession approval (e.g. Parent hardship request)..."
                                className="w-full border p-2 rounded text-sm focus:ring-violet-500 focus:border-violet-500"
                            />
                        </div>

                        <div className="border-t pt-3 space-y-2">
                            <label className="block text-sm font-medium text-gray-700">
                                Proof Document Category *
                            </label>
                            <select
                                className="w-full border p-2 rounded text-sm focus:ring-violet-500 focus:border-violet-500"
                                value={selectedDocumentTypeId}
                                onChange={(e) => {
                                    const dtId = e.target.value ? Number(e.target.value) : '';
                                    setSelectedDocumentTypeId(dtId);
                                    setProofFile(null);
                                    setReplaceProof(false);
                                    const existing = dtId
                                        ? studentDocuments.find((d) => d.document_type_id === Number(dtId))
                                        : undefined;
                                    setSelectedDocumentId(existing ? existing.id : null);
                                }}
                            >
                                <option value="">-- Select Document Category --</option>
                                {documentTypes.map((dt) => (
                                    <option key={dt.id} value={dt.id}>{dt.name}</option>
                                ))}
                            </select>

                            {selectedStudentId && selectedDocumentTypeId !== '' && (() => {
                                const existing = studentDocuments.find(
                                    (d) => d.document_type_id === Number(selectedDocumentTypeId)
                                );
                                if (existing && !replaceProof) {
                                    return (
                                        <div className="rounded border border-green-200 bg-green-50 p-2.5 text-xs text-green-800 space-y-1">
                                            <div className="font-semibold">
                                                ✓ Reusing existing proof: {existing.file_name}
                                            </div>
                                            {existing.uploaded_at && (
                                                <div className="text-green-700">Uploaded: {existing.uploaded_at}</div>
                                            )}
                                            <button
                                                type="button"
                                                onClick={() => setReplaceProof(true)}
                                                className="text-violet-700 underline font-medium"
                                            >
                                                Upload a new file instead
                                            </button>
                                        </div>
                                    );
                                }
                                return (
                                    <div className="space-y-1">
                                        <input
                                            type="file"
                                            accept=".pdf,.png,.jpg,.jpeg,.doc,.docx"
                                            onChange={(e) => {
                                                const f = e.target.files?.[0] || null;
                                                if (f && f.size > 1024 * 1024) {
                                                    alert('File too large. Maximum allowed size is 1 MB.');
                                                    e.target.value = '';
                                                    setProofFile(null);
                                                    return;
                                                }
                                                setProofFile(f);
                                            }}
                                            className="w-full text-xs text-gray-600 file:mr-2 file:py-1.5 file:px-3 file:rounded file:border-0 file:text-xs file:font-semibold file:bg-violet-50 file:text-violet-700 hover:file:bg-violet-100"
                                        />
                                        <p className="text-[11px] text-gray-500">Allowed: PDF, PNG, JPG, DOC, DOCX (Max 1 MB)</p>
                                        {existing && replaceProof && (
                                            <button
                                                type="button"
                                                onClick={() => {
                                                    setReplaceProof(false);
                                                    setProofFile(null);
                                                }}
                                                className="text-xs text-gray-500 underline"
                                            >
                                                Cancel replace (keep {existing.file_name})
                                            </button>
                                        )}
                                    </div>
                                );
                            })()}
                        </div>

                        {selectedConcession && (
                            <div>
                                <h3 className="font-semibold text-gray-700 mb-2 text-sm">Category Reference Values</h3>
                                <div className="border rounded overflow-hidden">
                                    <table className="min-w-full divide-y divide-gray-200 text-sm">
                                        <thead className="bg-gray-50">
                                            <tr>
                                                <th className="px-3 py-2 text-left font-medium text-gray-500">Fee Type</th>
                                                <th className="px-3 py-2 text-right font-medium text-gray-500">
                                                    Default ({selectedConcession.is_percentage ? '%' : '₹'})
                                                </th>
                                            </tr>
                                        </thead>
                                        <tbody className="bg-white divide-y divide-gray-200">
                                            {selectedConcession.items.map((item, idx) => (
                                                <tr key={idx}>
                                                    <td className="px-3 py-2 text-gray-900">{item.fee_type_name}</td>
                                                    <td className="px-3 py-2 text-right text-gray-900">{item.percentage}</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                                <p className="text-xs text-gray-500 mt-2">
                                    You can customize the exact ₹ request amount per installment in the table on the right.
                                </p>
                            </div>
                        )}
                    </div>

                    {/* Right: Student Installments */}
                    <div className="lg:col-span-2 bg-white p-4 rounded-lg shadow border">
                        <div className="flex flex-wrap justify-between items-center gap-2 mb-4">
                            <h3 className="font-semibold text-gray-800">Student Installments</h3>
                            {message && (
                                <span
                                    className={`text-sm font-medium px-3 py-1 rounded ${
                                        isErrorMessage
                                            ? 'bg-red-50 text-red-700 border border-red-200'
                                            : 'bg-green-50 text-green-700 border border-green-200'
                                    }`}
                                >
                                    {message}
                                </span>
                            )}
                        </div>

                        {installments.length === 0 ? (
                            <p className="text-gray-500 text-center py-8">Select a student to view installments.</p>
                        ) : (
                            <div className="overflow-x-auto">
                                <table className="min-w-full divide-y divide-gray-200 text-sm">
                                    <thead className="bg-gray-50">
                                        <tr>
                                            <th className="px-3 py-2 w-10">
                                                <input
                                                    type="checkbox"
                                                    checked={
                                                        eligibleInstallments.length > 0 &&
                                                        eligibleInstallments.every((i) =>
                                                            selectedInstallmentIds.includes(i.student_fee_id!)
                                                        )
                                                    }
                                                    onChange={handleSelectAll}
                                                />
                                            </th>
                                            <th className="px-3 py-2 text-left font-medium text-gray-500">Installment</th>
                                            <th className="px-3 py-2 text-right font-medium text-gray-500">Total Fee</th>
                                            <th className="px-3 py-2 text-right font-medium text-gray-500">Paid</th>
                                            <th className="px-3 py-2 text-right font-medium text-gray-500">Current Conc.</th>
                                            <th className="px-3 py-2 text-right font-medium text-gray-500">Remaining Due</th>
                                            <th className="px-3 py-2 text-right font-medium text-violet-600">New Concession Request (₹)</th>
                                            <th className="px-3 py-2 text-center font-medium text-gray-500">Status</th>
                                        </tr>
                                    </thead>
                                    <tbody className="bg-white divide-y divide-gray-200">
                                        {installments.map((inst) => {
                                            const sfId = inst.student_fee_id;
                                            const view = getInstallmentView(inst);
                                            const pendingReq = Number(inst.pending_concession_requested || 0);
                                            const maxReq = getMaxRequestableForInstallment(inst);
                                            const isDisabled = !sfId || maxReq <= 0;
                                            const isChecked = sfId ? selectedInstallmentIds.includes(sfId) : false;

                                            let disabledReason = '';
                                            if (view.calculatedDue <= 0) disabledReason = 'Installment is already Paid/Settled';
                                            else if (pendingReq > 0 && maxReq <= 0) disabledReason = 'Full remaining due is already under Pending Approval';

                                            const badgeStatus = view.isSettled
                                                ? 'Paid'
                                                : view.paidAmount > 0
                                                ? 'Partial'
                                                : 'Pending';

                                            return (
                                                <tr key={inst.sr} className={isChecked ? 'bg-violet-50' : ''}>
                                                    <td className="px-3 py-2 text-center" title={disabledReason}>
                                                        <input
                                                            type="checkbox"
                                                            checked={isChecked}
                                                            onChange={() => sfId && !isDisabled && handleToggleInstallment(sfId)}
                                                            disabled={isDisabled}
                                                        />
                                                    </td>
                                                    <td className="px-3 py-2 text-gray-900">
                                                        <div>{inst.title}</div>
                                                        {pendingReq > 0 && (
                                                            <span className="inline-block mt-0.5 rounded bg-blue-100 px-1.5 py-0.5 text-[11px] font-medium text-blue-800">
                                                                Pending Approval: {formatCurrencyINR(pendingReq)}
                                                            </span>
                                                        )}
                                                    </td>
                                                    <td className="px-3 py-2 text-right text-gray-900">{view.grossFee}</td>
                                                    <td className="px-3 py-2 text-right text-gray-900">{view.paidAmount}</td>
                                                    <td className="px-3 py-2 text-right text-gray-900">{view.concession}</td>
                                                    <td className="px-3 py-2 text-right font-medium text-gray-900">
                                                        {view.calculatedDue}
                                                    </td>
                                                    <td className="px-3 py-2 text-right">
                                                        {!isDisabled ? (
                                                            <input
                                                                type="number"
                                                                min="0"
                                                                max={maxReq}
                                                                step="any"
                                                                placeholder="0"
                                                                value={sfId ? (requestAmounts[sfId] ?? '') : ''}
                                                                onChange={(e) => sfId && handleAmountChange(sfId, e.target.value, maxReq)}
                                                                className="w-28 border border-violet-300 rounded px-2 py-1 text-right font-semibold text-violet-700 focus:outline-none focus:ring-1 focus:ring-violet-500"
                                                                title={`Max allowed: ₹${maxReq}`}
                                                            />
                                                        ) : (
                                                            <span className="text-gray-400">-</span>
                                                        )}
                                                    </td>
                                                    <td className="px-3 py-2 text-center">
                                                        <span
                                                            className={`px-2 py-1 rounded-full text-xs ${
                                                                badgeStatus === 'Paid'
                                                                    ? 'bg-green-100 text-green-800'
                                                                    : badgeStatus === 'Partial'
                                                                    ? 'bg-yellow-100 text-yellow-800'
                                                                    : 'bg-red-100 text-red-800'
                                                            }`}
                                                        >
                                                            {badgeStatus}
                                                        </span>
                                                    </td>
                                                </tr>
                                            );
                                        })}
                                    </tbody>
                                </table>
                            </div>
                        )}

                        <div className="mt-4 flex justify-end">
                            <button
                                onClick={handleRaiseRequest}
                                disabled={loading || selectedInstallmentIds.length === 0 || !selectedConcessionTitle}
                                className="bg-violet-600 text-white px-6 py-2 rounded shadow hover:bg-violet-700 disabled:opacity-50"
                            >
                                {loading ? 'Submitting Request...' : 'Request Concession Approval'}
                            </button>
                        </div>
                    </div>
                </div>

                {/* Selected Student's Request History */}
                {selectedStudentId && (
                    <div className="bg-white p-4 rounded-lg shadow border">
                        <h3 className="font-semibold text-gray-800 mb-3">Student Concession Request History</h3>
                        {studentRequests.length === 0 ? (
                            <p className="text-sm text-gray-500">No concession requests raised for this student yet.</p>
                        ) : (
                            <div className="overflow-x-auto">
                                <table className="min-w-full divide-y divide-gray-200 text-sm">
                                    <thead className="bg-gray-50">
                                        <tr>
                                            <th className="px-3 py-2 text-left text-gray-500">Installment</th>
                                            <th className="px-3 py-2 text-left text-gray-500">Category</th>
                                            <th className="px-3 py-2 text-right text-gray-500">Requested</th>
                                            <th className="px-3 py-2 text-right text-gray-500">Approved</th>
                                            <th className="px-3 py-2 text-left text-gray-500">Requested By</th>
                                            <th className="px-3 py-2 text-left text-gray-500">Approved / Rejected By</th>
                                            <th className="px-3 py-2 text-center text-gray-500">Status</th>
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-gray-200">
                                        {studentRequests.map((req) => (
                                            <tr key={req.id}>
                                                <td className="px-3 py-2">{req.installment_title}</td>
                                                <td className="px-3 py-2">{req.concession_title}</td>
                                                <td className="px-3 py-2 text-right font-medium">{formatCurrencyINR(req.requested_amount)}</td>
                                                <td className="px-3 py-2 text-right font-medium">
                                                    {req.approved_amount != null ? formatCurrencyINR(req.approved_amount) : '-'}
                                                </td>
                                                <td className="px-3 py-2 text-xs text-gray-600">
                                                    {req.requested_by_name || '-'}
                                                    {req.remarks ? <div className="text-gray-400">{req.remarks}</div> : null}
                                                </td>
                                                <td className="px-3 py-2 text-xs text-gray-600">
                                                    {req.approved_by_name || '-'}
                                                    {req.rejection_reason ? (
                                                        <div className="text-red-600">{req.rejection_reason}</div>
                                                    ) : null}
                                                </td>
                                                <td className="px-3 py-2 text-center">
                                                    <span
                                                        className={`px-2 py-0.5 rounded-full text-xs font-medium ${
                                                            req.status === 'Approved'
                                                                ? 'bg-green-100 text-green-800'
                                                                : req.status === 'Rejected'
                                                                ? 'bg-red-100 text-red-800'
                                                                : 'bg-blue-100 text-blue-800'
                                                        }`}
                                                    >
                                                        {req.status}
                                                    </span>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
};

export default StudentConcession;
