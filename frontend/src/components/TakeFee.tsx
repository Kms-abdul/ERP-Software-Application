import React, { useState, useEffect, useMemo, useRef } from 'react';
import api from '../api';
import { TrashIcon, PrinterIcon } from './icons';
import FeeReceipt from './FeeReceipt';
import { Page } from '../App';
import type {
    InstallmentReadView,
    StudentFeeSummary,
    FeeReceiptModalData,
} from '../types/fee';
import {
    buildReceiptDataFromApi,
    formatCurrencyINR,
    generateIdempotencyKey,
    getInstallmentBadge,
    getInstallmentView,
    getReceiptLineOpeningAmount,
    normalizePaymentAllocations,
    summarizeStudentInstallments,
} from '../utils/feeCalculations';

// Removed monthOrder in favor of Sr based dynamic grouping

const groupInstallments = (items: any[]) => {
    const installmentFees = items.filter(i => i.installment && i.installment !== "One-Time" && i.installment !== "None");
    const otherFees = items.filter(i => !i.installment || i.installment === "One-Time" || i.installment === "None");

    const groups: any[] = [];

    const byType: Record<string, any[]> = {};
    installmentFees.forEach(i => {
        const type = i.fee_type || "Tuition Fee";
        if (!byType[type]) byType[type] = [];
        byType[type].push(i);
    });

    Object.keys(byType).forEach(type => {
        const sorted = byType[type].sort((a, b) => (a.sr || 0) - (b.sr || 0));
        if (sorted.length === 0) return;

        let currentGroup = [sorted[0]];

        for (let i = 1; i < sorted.length; i++) {
            const prev = currentGroup[currentGroup.length - 1];
            const curr = sorted[i];
            const prevSr = prev.sr || 0;
            const currSr = curr.sr || 0;

            if (prevSr > 0 && currSr > 0 && currSr === prevSr + 1) {
                currentGroup.push(curr);
            } else {
                groups.push(createGroupedItem(type, currentGroup));
                currentGroup = [curr];
            }
        }
        if (currentGroup.length > 0) {
            groups.push(createGroupedItem(type, currentGroup));
        }
    });

    otherFees.forEach(f => {
        groups.push({
            title: f.fee_type === "General" ? "One-Time Fee" : f.fee_type,
            amount: parseFloat(f.amount_paid),
            concession: parseFloat(f.concession_amount),
            payable: parseFloat(f.gross_amount || f.amount_paid),
            originalItems: [f]
        });
    });

    return groups;
};

const createGroupedItem = (type: string, items: any[]) => {
    const start = items[0].installment.replace(" Fee", "");
    const end = items[items.length - 1].installment.replace(" Fee", "");

    let title = `${type} - ${start} Fee`;
    if (items.length > 1) {
        title = `Payment for ${start} Fee to ${end} Fee`;
    }

    const totalPaid = items.reduce((sum: number, i: any) => sum + parseFloat(i.amount_paid), 0);
    const totalConcession = items.reduce((sum: number, i: any) => sum + parseFloat(i.concession_amount), 0);
    const totalGross = items.reduce((sum: number, i: any) => sum + parseFloat(i.gross_amount || i.amount_paid), 0);

    return {
        title,
        amount: totalPaid,
        concession: totalConcession,
        payable: totalGross,
        originalItems: items
    };
};

type FeeStudent = StudentFeeSummary;
type FeeInstallment = InstallmentReadView;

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
    show_in_payment?: boolean;
    items: ConcessionItem[];
}

const InfoCard: React.FC<{
    title: string;
    value: string;
    bgColor: string;
    textColor: string;
    icon: React.ReactNode;
}> = ({ title, value, bgColor, textColor, icon }) => (
    <div className={`p-2 rounded-lg text-center ${bgColor}`}>
        <p className={`text-xs font-semibold ${textColor}`}>{title}</p>
        <div className="flex items-center justify-center space-x-1">
            {icon}
            <p className={`font-bold text-lg ${textColor}`}>{value}</p>
        </div>
    </div>
);

const InstallmentRow: React.FC<{
    installment: FeeInstallment;
    isSelected: boolean;
    onSelect: (sr: number) => void;
    isDisabled: boolean;
}> = ({ installment, isSelected, onSelect, isDisabled }) => {
    const { sr, title } = installment;
    const view = getInstallmentView(installment);
    const badge = getInstallmentBadge(installment);

    const isPartial = !view.isSettled && view.isPaidInCash;
    const isFullyPaid = view.isSettled;

    let details = `Gross = ${view.grossFee}`;
    if (view.concession > 0) details += `, Concession = ${view.concession}`;
    if (view.netPayable !== null) details += `, Net = ${view.netPayable}`;

    let rowClass = "bg-white hover:bg-gray-50";

    if (view.hasBalanceDiscrepancy) {
        details += `, Paid = ${view.paidAmount}, Due = ${view.calculatedDue} (Discrepancy)`;
        rowClass = "bg-amber-50 text-amber-900 hover:bg-amber-100";
    } else if (isFullyPaid) {
        details += `, Paid = ${view.paidAmount}, Due = 0 (${badge.label})`;
        rowClass = "bg-green-100 text-green-800 hover:bg-green-200";
    } else if (isPartial) {
        details += `, Paid = ${view.paidAmount}, Due = ${view.calculatedDue}`;
        rowClass = "bg-red-50 text-red-800 hover:bg-red-100";
    } else if (view.calculatedDue > 0) {
        details += `, Due = ${view.calculatedDue}`;
        rowClass = "bg-red-50 text-red-800 hover:bg-red-100";
    }

    if (isSelected) {
        rowClass += " bg-violet-100";
    }

    if (isDisabled) {
        rowClass += " opacity-50 cursor-not-allowed";
    }

    return (
        <tr className={rowClass}>
            <td
                className="border px-2 py-2 text-center"
                title={isDisabled ? "Pay previous installment(s) of this fee category in full first" : undefined}
            >
                {isFullyPaid ? (
                    <span className="text-green-600 font-bold" title={badge.label}>✔</span>
                ) : (
                    <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => !isDisabled && onSelect(sr)}
                        disabled={isDisabled}
                        className="h-4 w-4 text-violet-600 border-gray-300 rounded focus:ring-violet-500 disabled:opacity-50 disabled:cursor-not-allowed"
                    />
                )}
            </td>
            <td className="border px-2 py-2 text-center text-sm text-gray-600">{sr}</td>
            <td className="border px-2 py-2 text-sm text-gray-800">
                {title}
                {Number(installment.pending_concession_requested || 0) > 0 && (
                    <span className="ml-2 inline-block rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800">
                        Pending Conc. Req: ₹{Number(installment.pending_concession_requested).toLocaleString('en-IN')}
                    </span>
                )}
                {view.hasAnyAnomaly && (
                    <span className="ml-2 inline-block rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                        Anomaly
                    </span>
                )}
            </td>
            <td className="border px-2 py-2 text-xs text-gray-500">{details}</td>
        </tr>
    );
};
const getLocalDate = () => {
    const now = new Date();
    const year = now.getFullYear();
    const month = String(now.getMonth() + 1).padStart(2, '0');
    const day = String(now.getDate()).padStart(2, '0');

    return `${year}-${month}-${day}`;
};

const TakeFee: React.FC<{ navigateTo?: (page: Page) => void }> = () => {
    const [allowBackdatedPayment, setAllowBackdatedPayment] =
        useState(false);
    const [isParameterLoading, setIsParameterLoading] =
        useState(true);
    const [students, setStudents] = useState<FeeStudent[]>([]);
    const [classes, setClasses] = useState<string[]>([]);
    const [sectionOptions, setSectionOptions] = useState<string[]>([]);
    const [selectedClass, setSelectedClass] = useState('');
    const [selectedSection, setSelectedSection] = useState('');
    const [selectedStudentId, setSelectedStudentId] = useState<number | null>(null);
    const [searchTerm, setSearchTerm] = useState('');
    const [isCollectingFee, setIsCollectingFee] = useState(false);

    // ─── Role-Based Access Control ───────────────────────────────────────────────
    // Reads the user role from localStorage (set during login).
    // Only users with role "admin" can cancel/delete receipts.
    let isAdmin = false;
    try {
        const user = JSON.parse(localStorage.getItem('user') || '{}');
        isAdmin = (user.role === 'Admin' || user.role === 'Director');
    } catch {
        // Malformed JSON in localStorage; default to non-admin
    }
    // ─────────────────────────────────────────────────────────────────────────────
    const selectedStudent = useMemo(
        () => students.find(s => s.student_id === selectedStudentId),
        [students, selectedStudentId]
    );

    const [installments, setInstallments] = useState<FeeInstallment[]>([]);
    const [summary, setSummary] = useState({ totalPaids: 0, totalDue: 0, currentDue: 0, hasAnyAnomaly: false, hasBalanceDiscrepancy: false });
    const [reconciliationBlockMessage, setReconciliationBlockMessage] = useState('');
    const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey());

    const [selectedIds, setSelectedIds] = useState<number[]>([]);
    const [itemPayAmounts, setItemPayAmounts] = useState<Record<number, string>>({});
    const [selectedConcession, setSelectedConcession] = useState('0');
    const [appliedConcession, setAppliedConcession] = useState(0);
    const [itemConcessions, setItemConcessions] = useState<Record<number, number>>({});
    const [paidInput, setPaidInput] = useState('0');

    const [concessions, setConcessions] = useState<Concession[]>([]);
    const [feeTypes, setFeeTypes] = useState<{ id: number; fee_type: string }[]>([]);
    const [selectedFeeType, setSelectedFeeType] = useState('');

    const [showHistory, setShowHistory] = useState(false);
    const [paymentHistory, setPaymentHistory] = useState<any[]>([]);
    const [showCancelled, setShowCancelled] = useState(false);

    const fetchPaymentHistory = async () => {
        if (!selectedStudent) return;
        try {
            const response = await api.get(
                `/fees/payments/${selectedStudent.student_id}?show_cancelled=${showCancelled}`
            );
            setPaymentHistory(response.data);
            setShowHistory(true);
        } catch (error) {
            console.error("Error fetching payment history:", error);
            alert("Failed to fetch payment history.");
        }
    };

    useEffect(() => {
        if (showHistory) {
            fetchPaymentHistory();
        }
    }, [showCancelled]);

    const handleDeleteReceipt = async (receiptNo: string) => {
        // Guard: only admins can cancel receipts
        if (!isAdmin) {
            alert("Access Denied: Only administrators are allowed to cancel receipts.");
            return;
        }

        if (
            !window.confirm(
                "Are you sure you want to cancel this ENTIRE RECEIPT? This will revert all associated fee payments."
            )
        )
            return;

        const reason = prompt("Please enter a valid reason for cancellation:");
        if (!reason || reason.trim() === "") {
            alert("Cancellation aborted. Reason is required.");
            return;
        }

        try {
            await api.post(`/fees/receipts/${encodeURIComponent(receiptNo)}/cancel`, {
                reason,
                student_id: selectedStudent?.student_id,
                branch: selectedStudent?.branch,
            });

            alert("Receipt cancelled successfully.");
            fetchPaymentHistory();

            if (selectedStudent) {
                const globalBranch = localStorage.getItem('currentBranch') || 'All';
                const branchParam =
                    globalBranch === "All Branches" || globalBranch === "All" ? "All" : globalBranch;
                const response = await api.get(
                    `/fees/student-details/${selectedStudent.student_id}?branch=${branchParam}`
                );
                setInstallments(response.data.installments || []);
            }
        } catch (error: any) {
            console.error("Error deleting receipt:", error);
            alert(error.response?.data?.error || "Failed to delete receipt.");
        }
    };

    const printSeqRef = useRef(0);
    const preserveNoticeOnInstallmentsRef = useRef(false);

    const closeHistoryModal = () => {
        printSeqRef.current += 1;
        setShowHistory(false);
    };

    const handlePrintHistoryReceipt = async (receiptNo: string) => {
        const reqSeq = ++printSeqRef.current;
        try {
            const params: Record<string, any> = {};
            if (selectedStudent?.branch) params.branch = selectedStudent.branch;
            if (selectedStudent?.student_id) params.student_id = selectedStudent.student_id;
            const res = await api.get(`/reports/fees/receipt/${receiptNo}`, { params });
            if (reqSeq !== printSeqRef.current) return;
            const payments = res.data.items || [];
            if (payments.length === 0) return;

            const enrichedPayments = payments.map((p: any) => {
                const match = installments.find(
                    i => i.title === p.installment || i.title === `${p.installment} Fee`
                );
                return {
                    ...p,
                    gross_amount: getReceiptLineOpeningAmount(p, res.data),
                    sr: match ? match.sr : 0,
                };
            });

            const groupedItems = groupInstallments(enrichedPayments);
            setReceiptData(
                buildReceiptDataFromApi(
                    res.data,
                    groupedItems.map((g) => ({ title: g.title, payable: g.payable })),
                    receiptNo
                )
            );
            setShowReceipt(true);
            setShowHistory(false);
        } catch (err) {
            if (reqSeq !== printSeqRef.current) return;
            console.error('Error loading canonical history receipt:', err);
            const payments = paymentHistory.filter(p => p.receipt_no === receiptNo);
            if (payments.length === 0) return;
            const totalPaid = payments.reduce((sum, p) => sum + parseFloat(p.amount_paid), 0);
            const totalConcession = payments.reduce((sum, p) => sum + parseFloat(p.concession_amount), 0);
            const totalGross =
                payments.reduce((sum, p) => sum + parseFloat(p.gross_amount || 0), 0) ||
                totalPaid + totalConcession;
            const totalDue = payments.reduce((sum, p) => sum + parseFloat(p.due_amount || 0), 0);
            const enrichedPayments = payments.map(p => {
                const match = installments.find(
                    i => i.title === p.installment || i.title === `${p.installment} Fee`
                );
                return {
                    ...p,
                    gross_amount: getReceiptLineOpeningAmount(p),
                    sr: match ? match.sr : 0,
                };
            });
            const groupedItems = groupInstallments(enrichedPayments);
            const data: FeeReceiptModalData = {
                studentName: selectedStudent?.name || '',
                fatherName: selectedStudent?.fatherName || '',
                fatherPhone: selectedStudent?.fatherPhone || '',
                admissionNo: selectedStudent?.admNo || '',
                branch: selectedStudent?.branch || '',
                className: selectedStudent?.class || '',
                receiptNo: receiptNo,
                paymentDate: payments[0].payment_date,
                paymentMode: payments[0].mode,
                paymentNote: '',
                items: groupedItems.map((g) => ({ title: g.title, payable: g.payable })),
                amount: totalGross,
                concession: totalConcession,
                payable: totalGross - totalConcession,
                paid: totalPaid,
                due: totalDue
            };
            setReceiptData(data);
            setShowReceipt(true);
            setShowHistory(false);
        }
    };

    const filteredInstallments = useMemo(() => {
        if (!selectedFeeType) return [];
        return installments.filter(i => i.fee_type_id === Number(selectedFeeType));
    }, [installments, selectedFeeType]);

    useEffect(() => {
        const fetchFeeTypes = async () => {
            try {
                const response = await api.get('/fee-types');
                const data = response.data.fee_types || response.data;
                setFeeTypes(Array.isArray(data) ? data : []);
            } catch (error) {
                console.error("Error fetching fee types:", error);
            }
        };
        fetchFeeTypes();
    }, []);

    const handleFeeTypeChange = async (e: React.ChangeEvent<HTMLSelectElement>) => {
        const feeTypeIdStr = e.target.value;
        setSelectedFeeType(feeTypeIdStr);

        if (!feeTypeIdStr || !selectedStudent) return;

        const feeTypeId = Number(feeTypeIdStr);
        const exists = installments.some(i => i.fee_type_id === feeTypeId);
        if (exists) return;

        alert("This fee type is not assigned to the student.");
    };
    useEffect(() => {
        const fetchConcessions = async () => {
            try {
                const response = await api.get('/concessions');
                setConcessions(response.data.concessions);
            } catch (error) {
                console.error('Error fetching concessions:', error);
            }
        };
        fetchConcessions();
    }, []);

    const [showReceipt, setShowReceipt] = useState(false);
    const [receiptData, setReceiptData] = useState<any>(null);
    const [schoolReceiptNo, setSchoolReceiptNo] = useState('');
    const [paymentNote, setPaymentNote] = useState('');
    const [paymentMode, setPaymentMode] = useState('Cash');
    const [paymentDate, setPaymentDate] = useState(new Date().toISOString().split('T')[0]);
    useEffect(() => {
        const fetchPaymentSettings = async () => {
            try {
                const response = await api.get('/fees/payment-settings');

                const allowed =
                    response.data?.allow_backdated_payment === true;

                setAllowBackdatedPayment(allowed);

                if (!allowed) {
                    setPaymentDate(getLocalDate());
                }
            } catch (error) {
                console.error('Failed to fetch fee payment settings:', error);

                // Fail closed if settings cannot be fetched.
                setAllowBackdatedPayment(false);
                setPaymentDate(getLocalDate());
            } finally {
                setIsParameterLoading(false);
            }
        };

        fetchPaymentSettings();
    }, []);
    const [transactionId, setTransactionId] = useState('');
    const [transactionIdDescription, setTransactionIdDescription] = useState('');
    const [chequeNo, setChequeNo] = useState('');
    const [bankName, setBankName] = useState('');
    const [chequeDate, setChequeDate] = useState('');

    useEffect(() => {
        const fetchClasses = async () => {
            try {
                const response = await api.get('/classes');
                const classNames: string[] = response.data.classes.map((c: any) => String(c.class_name));
                setClasses([...new Set(classNames)]);
            } catch (error) {
                console.error('Error fetching classes:', error);
            }
        };
        fetchClasses();
    }, []);

    useEffect(() => {
        const fetchSections = async () => {
            if (!selectedClass) {
                setSectionOptions([]);
                setSelectedSection('');
                return;
            }
            try {
                const branch = localStorage.getItem('currentBranch') || 'All';
                const academicYear = localStorage.getItem('academicYear') || '';
                const response = await api.get('/sections', {
                    params: { class: selectedClass, branch, academic_year: academicYear }
                });
                setSectionOptions(response.data.sections || []);
            } catch (error) {
                console.error('Error fetching sections:', error);
                setSectionOptions([]);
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
                params.append(
                    "branch",
                    globalBranch === "All Branches" || globalBranch === "All" ? "All" : globalBranch
                );
                const response = await api.get(`/fees/students?${params.toString()}`);
                const { data } = response;
                setStudents(Array.isArray(data) ? data : data.students || []);
            } catch (error) {
                console.error('Error fetching students:', error);
                setStudents([]);
            }
        };
        fetchStudents();
    }, [selectedClass, selectedSection, searchTerm]);

    useEffect(() => {
        const fetchInstallments = async () => {
            if (selectedStudent) {
                try {
                    const globalBranch = localStorage.getItem('currentBranch') || 'All';
                    const branchParam =
                        globalBranch === "All Branches" || globalBranch === "All" ? "All" : globalBranch;
                    const response = await api.get(
                        `/fees/student-details/${selectedStudent.student_id}?branch=${branchParam}`
                    );
                    setInstallments(response.data.installments || []);
                } catch (error) {
                    console.error('Error fetching installments:', error);
                    setInstallments([]);
                }
            } else {
                setInstallments([]);
            }
            handleReset();
            setSelectedConcession('0');
            setAppliedConcession(0);
            setItemConcessions({});
            setShowCancelled(false);
        };
        fetchInstallments();
    }, [selectedStudent]);

    useEffect(() => {
        if (preserveNoticeOnInstallmentsRef.current) {
            preserveNoticeOnInstallmentsRef.current = false;
        } else {
            setReconciliationBlockMessage('');
        }
        setSummary(summarizeStudentInstallments(installments));
    }, [installments]);

    const toPaise = (n: number) => Math.round((Number.isFinite(n) ? n : 0) * 100);

    const isInstallmentFullyCovered = (
        inst: FeeInstallment,
        selIds: number[],
        payMap: Record<number, string>,
        concMap: Record<number, number>
    ): boolean => {
        const view = getInstallmentView(inst);
        if (view.isSettled) return true;
        if (!selIds.includes(inst.sr)) return false;
        const conc = concMap[inst.sr] || 0;
        const payNow = Number(payMap[inst.sr] ?? 0);
        return toPaise(payNow) + toPaise(conc) >= toPaise(view.calculatedDue);
    };

    const isInstallmentSelectable = (inst: FeeInstallment): boolean => {
        const view = getInstallmentView(inst);
        if (view.isSettled) return false;
        const idx = installments.findIndex(i => i.sr === inst.sr);
        if (idx <= 0) return true;
        return installments
            .slice(0, idx)
            .filter(p => p.fee_type_id === inst.fee_type_id)
            .every(p => isInstallmentFullyCovered(p, selectedIds, itemPayAmounts, itemConcessions));
    };

    const pruneLaterSameCategorySelections = (
        candidateIds: number[],
        payMap: Record<number, string>,
        concMap: Record<number, number>
    ) => {
        const validSet = new Set<number>();
        const nextPay: Record<number, string> = { ...payMap };
        const nextConc: Record<number, number> = { ...concMap };

        for (let i = 0; i < installments.length; i++) {
            const inst = installments[i];
            if (!candidateIds.includes(inst.sr)) continue;
            const earlierSameTypeCleared = installments
                .slice(0, i)
                .filter(p => p.fee_type_id === inst.fee_type_id)
                .every(p => {
                    const v = getInstallmentView(p);
                    if (v.isSettled) return true;
                    if (!validSet.has(p.sr)) return false;
                    const conc = nextConc[p.sr] || 0;
                    const payNow = Number(nextPay[p.sr] ?? 0);
                    return toPaise(payNow) + toPaise(conc) >= toPaise(v.calculatedDue);
                });

            if (earlierSameTypeCleared) {
                validSet.add(inst.sr);
            } else {
                delete nextPay[inst.sr];
                delete nextConc[inst.sr];
            }
        }
        return {
            ids: installments.filter(i => validSet.has(i.sr)).map(i => i.sr),
            payMap: nextPay,
            concMap: nextConc,
        };
    };

    const handleSelect = (sr: number) => {
        const inst = installments.find(i => i.sr === sr);
        if (!inst) return;
        const isCurrentlySelected = selectedIds.includes(sr);
        if (isCurrentlySelected) {
            const rawNextIds = selectedIds.filter(id => id !== sr);
            const rawNextPay = { ...itemPayAmounts };
            delete rawNextPay[sr];
            const rawNextConc = { ...itemConcessions };
            delete rawNextConc[sr];

            const pruned = pruneLaterSameCategorySelections(rawNextIds, rawNextPay, rawNextConc);
            setSelectedIds(pruned.ids);
            setItemPayAmounts(pruned.payMap);
            setItemConcessions(pruned.concMap);
            setAppliedConcession(
                Object.values(pruned.concMap).reduce((s, v) => s + (Number(v) || 0), 0)
            );
        } else {
            if (!isInstallmentSelectable(inst)) {
                alert("Please select and pay earlier installment(s) of this fee category in full first.");
                return;
            }
            const nextIds = [...selectedIds, sr].sort((a, b) => a - b);
            const conc = itemConcessions[sr] || 0;
            const defaultPay = Math.max(0, getInstallmentView(inst).calculatedDue - conc);
            setSelectedIds(nextIds);
            setItemPayAmounts(prev => ({
                ...prev,
                [sr]: String(Math.round(defaultPay * 100) / 100),
            }));
        }
    };

    const handleApplyConcession = () => {
        if (selectedConcession === '0') {
            const updated: Record<number, string> = { ...itemPayAmounts };
            for (const item of installments.filter(i => selectedIds.includes(i.sr))) {
                updated[item.sr] = String(getInstallmentView(item).calculatedDue);
            }
            const pruned = pruneLaterSameCategorySelections(selectedIds, updated, {});
            setSelectedIds(pruned.ids);
            setItemPayAmounts(pruned.payMap);
            setItemConcessions(pruned.concMap);
            setAppliedConcession(0);
            return;
        }

        const concession = concessions.find(c => c.title === selectedConcession);
        if (!concession) {
            setAppliedConcession(0);
            setItemConcessions({});
            return;
        }

        let totalDiscount = 0;
        const newItemConcessions: Record<number, number> = {};
        const selectedItemsList = installments.filter(i => selectedIds.includes(i.sr));
        const skippedItems: string[] = [];

        for (const item of selectedItemsList) {
            const rule = concession.items.find(i => i.fee_type_id === item.fee_type_id);
            if (rule) {
                if ((item.concession || 0) > 0) continue;
                if (item.due_date && paymentDate > item.due_date) {
                    skippedItems.push(`${item.title} (Due: ${item.due_date})`);
                    continue;
                }
                const amountToPay = getInstallmentView(item).calculatedDue;
                let discount = 0;
                if (concession.is_percentage) {
                    discount = amountToPay * (rule.percentage / 100);
                } else {
                    discount = Math.min(amountToPay, rule.percentage);
                }
                discount = Math.round(discount);
                newItemConcessions[item.sr] = discount;
                totalDiscount += discount;
            }
        }

        const nextPay: Record<number, string> = { ...itemPayAmounts };
        for (const item of selectedItemsList) {
            const maxPay = Math.max(
                0,
                getInstallmentView(item).calculatedDue - (newItemConcessions[item.sr] || 0)
            );
            const cur = Number(nextPay[item.sr] ?? maxPay);
            nextPay[item.sr] = String(Math.round(Math.min(cur, maxPay) * 100) / 100);
        }
        const pruned = pruneLaterSameCategorySelections(selectedIds, nextPay, newItemConcessions);
        setSelectedIds(pruned.ids);
        setItemPayAmounts(pruned.payMap);
        setItemConcessions(pruned.concMap);
        setAppliedConcession(
            Object.values(pruned.concMap).reduce((s, v) => s + (Number(v) || 0), 0)
        );

        if (skippedItems.length > 0) {
            alert(
                `Concession was NOT applied to the following installments because the Payment Date (${paymentDate}) is after the Due Date:\n\n- ${skippedItems.join('\n- ')}`
            );
        }
    };

    const selectedItems = installments.filter(i => selectedIds.includes(i.sr));

    const amount = selectedItems.reduce((sum, item) => {
        return sum + getInstallmentView(item).calculatedDue;
    }, 0);

    const payable = Math.max(0, amount - appliedConcession);
    const due = Math.max(0, payable - (Number(paidInput) || 0));

    useEffect(() => {
        if (selectedIds.length === 0) {
            setPaidInput('0');
            return;
        }
        const totalFromItems = selectedItems.reduce((sum, item) => {
            const maxPay = Math.max(
                0,
                getInstallmentView(item).calculatedDue - (itemConcessions[item.sr] || 0)
            );
            const raw = itemPayAmounts[item.sr];
            const val = raw !== undefined && raw !== '' ? Math.min(Math.max(0, Number(raw) || 0), maxPay) : 0;
            return sum + val;
        }, 0);
        setPaidInput(String(Math.round(totalFromItems * 100) / 100));
    }, [selectedIds, itemPayAmounts, itemConcessions]);

    const handleItemPayAmountChange = (item: FeeInstallment, rawValue: string) => {
        let nextVal = rawValue;
        if (rawValue !== '') {
            const num = Number(rawValue);
            if (Number.isNaN(num) || num < 0) return;
            const maxPay = Math.max(
                0,
                getInstallmentView(item).calculatedDue - (itemConcessions[item.sr] || 0)
            );
            nextVal = num > maxPay ? String(maxPay) : rawValue;
        }
        const nextPayMap = { ...itemPayAmounts, [item.sr]: nextVal };
        const pruned = pruneLaterSameCategorySelections(selectedIds, nextPayMap, itemConcessions);
        setSelectedIds(pruned.ids);
        setItemPayAmounts(pruned.payMap);
        if (Object.keys(pruned.concMap).length !== Object.keys(itemConcessions).length) {
            setItemConcessions(pruned.concMap);
            setAppliedConcession(
                Object.values(pruned.concMap).reduce((s, v) => s + (Number(v) || 0), 0)
            );
        }
    };

    const handleReset = (preserveNotice = false) => {
        setSelectedIds([]);
        setItemPayAmounts({});
        setSelectedConcession('0');
        setAppliedConcession(0);
        setItemConcessions({});
        setPaidInput('0');
        setSchoolReceiptNo('');
        setPaymentNote('');
        setPaymentMode('Cash');
        setPaymentDate(new Date().toISOString().split('T')[0]);
        setTransactionId('');
        setTransactionIdDescription('');
        setChequeNo('');
        setBankName('');
        setChequeDate('');
        if (!preserveNotice) {
            setReconciliationBlockMessage('');
        }
        setIdempotencyKey(generateIdempotencyKey());
    };

    const handleTakeFee = async () => {
        if (!selectedStudent || selectedItems.length === 0) {
            alert('Please select a student and at least one installment to pay.');
            return;
        }

        const rawAllocations = selectedItems
            .map((item: FeeInstallment) => {
                const currentConcession = itemConcessions[item.sr] || 0;
                const maxAllowed = Math.max(0, getInstallmentView(item).calculatedDue - currentConcession);
                const enteredPay = Number(itemPayAmounts[item.sr] || 0);
                const allocatedAmount = Math.min(maxAllowed, Math.max(0, Number.isFinite(enteredPay) ? enteredPay : 0));
                return {
                    student_fee_id: item.student_fee_id,
                    amount: allocatedAmount,
                    concession_amount: currentConcession
                };
            })
            .filter(a => a.amount > 0 || a.concession_amount > 0);

        if (rawAllocations.length === 0) {
            alert('Please enter a positive payment amount on at least one selected installment.');
            return;
        }

        // Verify sequential full payment within each fee_type_id category
        for (const item of selectedItems) {
            const idx = installments.findIndex(i => i.sr === item.sr);
            const earlierUnpaid = installments
                .slice(0, idx)
                .filter(p => p.fee_type_id === item.fee_type_id)
                .find(p => !isInstallmentFullyCovered(p, selectedIds, itemPayAmounts, itemConcessions));
            if (earlierUnpaid) {
                alert(
                    `To pay "${item.title}", please select and pay earlier installment "${earlierUnpaid.title}" in full first.`
                );
                return;
            }
        }

        const totalCollectNow = rawAllocations.reduce((s, a) => s + a.amount, 0);
        const confirmPayment = window.confirm(
            'Are you sure you want to collect ' + formatCurrencyINR(totalCollectNow) + ' from ' + selectedStudent.name + '?'
        );

        if (!confirmPayment) return;
        if (isCollectingFee) return;
        setIsCollectingFee(true);
        setReconciliationBlockMessage('');

        try {
            const feeAllocations = normalizePaymentAllocations(rawAllocations);

            const globalBranch = localStorage.getItem('currentBranch') || 'All';
            const branchParam =
                globalBranch === "All Branches" || globalBranch === "All" ? "All" : globalBranch;
            const response = await api.post(`/fees/payment?branch=${branchParam}`, {
                student_id: selectedStudent.student_id,
                amount_paid: totalCollectNow.toFixed(2),
                idempotency_key: idempotencyKey,
                payment_mode: paymentMode,
                payment_date: paymentDate,
                note: paymentNote,
                receipt_no: schoolReceiptNo,
                external_transaction_reference: transactionId,
                external_transaction_description: transactionIdDescription,
                transaction_id: transactionId,
                transaction_id_description: transactionIdDescription,
                cheque_no: chequeNo,
                bank_name: bankName,
                cheque_date: chequeDate,
                fee_allocations: feeAllocations
            });

            const realReceiptNo = response.data.receipt_no;
            setIdempotencyKey(generateIdempotencyKey());

            const receiptLineItemsRaw = selectedItems
                .map((item: FeeInstallment) => {
                    const alloc = feeAllocations.find(a => a.student_fee_id === item.student_fee_id);
                    if (!alloc) return null;
                    const feeTypeMatch = feeTypes.find(ft => ft.id === item.fee_type_id);
                    return {
                        installment: item.title,
                        fee_type: feeTypeMatch?.fee_type || "Tuition Fee",
                        sr: item.sr,
                        amount_paid: parseFloat(alloc.amount),
                        concession_amount: parseFloat(alloc.concession_amount),
                        gross_amount: getInstallmentView(item).calculatedDue
                    };
                })
                .filter((x): x is NonNullable<typeof x> => x !== null);
            const groupedReceiptItems = groupInstallments(receiptLineItemsRaw);

            if (response.data.reconciliation_warning) {
                preserveNoticeOnInstallmentsRef.current = true;
                setReconciliationBlockMessage(
                    'Payment recorded. Note: One or more installments have a historical ledger discrepancy flagged for Admin reconciliation.'
                );
            }

            if (response.data.receipt) {
                setReceiptData(
                    buildReceiptDataFromApi(
                        response.data.receipt,
                        groupedReceiptItems.map(g => ({ title: g.title, payable: g.payable })),
                        realReceiptNo
                    )
                );
            } else {
                try {
                    const receiptRes = await api.get(`/reports/fees/receipt/${realReceiptNo}`, {
                        params: { student_id: selectedStudent.student_id, branch: selectedStudent.branch }
                    });
                    setReceiptData(
                        buildReceiptDataFromApi(
                            receiptRes.data,
                            groupedReceiptItems.map(g => ({ title: g.title, payable: g.payable })),
                            realReceiptNo
                        )
                    );
                } catch {
                    setReceiptData({
                        studentName: selectedStudent.name,
                        fatherName: selectedStudent.fatherName,
                        fatherPhone: selectedStudent.fatherPhone,
                        admissionNo: selectedStudent.admNo,
                        branch: selectedStudent.branch,
                        className: selectedStudent.class,
                        receiptNo: realReceiptNo,
                        paymentDate,
                        paymentMode,
                        paymentNote,
                        chequeNo,
                        bankName,
                        chequeDate,
                        externalTransactionReference: transactionId,
                        items: groupedReceiptItems.map(g => ({ title: g.title, payable: g.payable })),
                        amount,
                        concession: appliedConcession,
                        payable,
                        paid: Number(paidInput),
                        due
                    });
                }
            }
            setShowReceipt(true);

            try {
                const params = new URLSearchParams();
                if (selectedClass) params.append('class', selectedClass);
                if (selectedSection) params.append('section', selectedSection);
                params.append("branch", branchParam);

                const stResponse = await api.get(`/fees/students?${params}`);
                const stData = stResponse.data;
                setStudents(Array.isArray(stData) ? stData : stData.students || []);

                const instResponse = await api.get(
                    `/fees/student-details/${selectedStudent.student_id}?branch=${branchParam}`
                );
                setInstallments(instResponse.data.installments || []);
            } catch (refreshError: any) {
                console.error('Payment succeeded, but balance refresh failed:', refreshError);
                preserveNoticeOnInstallmentsRef.current = true;
                setReconciliationBlockMessage(
                    'Payment was recorded, but student balances could not be refreshed. Please reload or re-select the student.'
                );
            }
        } catch (error: any) {
            console.error('Error recording payment:', error);
            const errMsg = error.response?.data?.error || "Failed to record payment";
            alert(errMsg);
        } finally {
            setIsCollectingFee(false);
        }
    };

    const handleCloseReceipt = () => {
        setShowReceipt(false);
        setReceiptData(null);
        handleReset(Boolean(reconciliationBlockMessage));
    };

    const RupeeIcon = () => <span className="font-sans">₹</span>;

    return (
        <div className="container-fluid mx-auto bg-gray-50">
            <div className="p-1 md:p-4">
                <div className="bg-white rounded-lg shadow-lg p-3 md:p-4">
                    <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
                        {/* Left Column */}
                        <div className="lg:col-span-3 space-y-4">
                            <h3 className="text-lg font-semibold text-gray-800 flex items-center">
                                <RupeeIcon />&nbsp;Charge Fee
                            </h3>

                            <div className="p-3 md:p-4 border rounded-lg shadow-sm bg-violet-50/50 space-y-3">
                                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                                    <input
                                        type="text"
                                        placeholder="Search Adm No or Name..."
                                        value={searchTerm}
                                        onChange={e => setSearchTerm(e.target.value)}
                                        className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500 text-sm"
                                    />
                                    <select
                                        value={selectedClass}
                                        onChange={e => {
                                            setSelectedClass(e.target.value);
                                            setSelectedSection('');
                                        }}
                                        className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500 text-sm"
                                    >
                                        <option value="">-- Select Class --</option>
                                        {classes.map(c => <option key={c} value={c}>{c}</option>)}
                                    </select>
                                    <select
                                        value={selectedSection}
                                        onChange={e => setSelectedSection(e.target.value)}
                                        className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500 text-sm"
                                    >
                                        <option value="">-- Select Section --</option>
                                        {sectionOptions.map(section => (
                                            <option key={section} value={section}>{section}</option>
                                        ))}
                                    </select>

                                </div>
                                <div>
                                    <select
                                        value={selectedStudentId || ''}
                                        onChange={e => setSelectedStudentId(Number(e.target.value) || null)}
                                        className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500 text-sm"
                                    >
                                        <option value="">-- Select Student --</option>
                                        {students.map(s => (
                                            <option key={s.student_id} value={s.student_id}>
                                                {s.name} ({s.admNo})
                                            </option>
                                        ))}
                                    </select>
                                    <div className="w-full sm:w-64 max-md:mt-2">
                                        <select
                                            value={selectedFeeType}
                                            onChange={handleFeeTypeChange}
                                            disabled={!selectedStudent}
                                            className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500 text-sm"
                                        >
                                            <option value="">-- Select Fee Type --</option>
                                            {feeTypes.map(ft => (
                                                <option key={ft.id} value={ft.id}>
                                                    {ft.fee_type}
                                                </option>
                                            ))}
                                        </select>
                                    </div>
                                </div>
                                <div className="flex items-center space-x-2">
                                    <button className="text-sm px-3 py-1.5 bg-blue-600 text-white rounded-md hover:bg-blue-700">
                                        Student
                                    </button>
                                </div>
                            </div>

                            {reconciliationBlockMessage && (
                                <div className="flex items-start justify-between gap-2 rounded border border-amber-400 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                                    <div>
                                        <strong>Ledger Notice:</strong> {reconciliationBlockMessage}
                                    </div>
                                    <button
                                        type="button"
                                        onClick={() => setReconciliationBlockMessage('')}
                                        className="font-bold text-amber-800 hover:text-amber-950"
                                        aria-label="Dismiss notice"
                                    >
                                        ×
                                    </button>
                                </div>
                            )}

                            {selectedStudent && summary.hasAnyAnomaly && (
                                <div className="rounded border border-amber-400 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                                    Historical fee discrepancy or anomaly detected on one or more installments. Canonical calculated due amounts are shown below.
                                </div>
                            )}

                            {selectedStudent && (
                                <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                                    <InfoCard
                                        title="Total Paids"
                                        value={summary.totalPaids.toLocaleString()}
                                        bgColor="bg-green-100"
                                        textColor="text-green-800"
                                        icon={<RupeeIcon />}
                                    />
                                    <InfoCard
                                        title="Current Due"
                                        value={summary.currentDue.toLocaleString()}
                                        bgColor="bg-blue-100"
                                        textColor="text-blue-800"
                                        icon={<RupeeIcon />}
                                    />
                                    <InfoCard
                                        title="Total Due"
                                        value={summary.totalDue.toLocaleString()}
                                        bgColor="bg-orange-100"
                                        textColor="text-orange-800"
                                        icon={<RupeeIcon />}
                                    />
                                </div>
                            )}

                            <div className="flex items-center justify-between">
                                <h4 className="font-semibold text-gray-700">
                                    Details{' '}
                                    <span className="text-sm text-black-500 font-normal ml-3">
                                        {selectedStudent
                                            ? `Student Name: ${selectedStudent.name} || FatherName: ${selectedStudent.fatherName} || Adm No: ${selectedStudent.admNo} || Phone: ${selectedStudent.fatherPhone}`
                                            : 'Details : N/A'}
                                    </span>
                                </h4>
                            </div>

                            <div className="border rounded-lg overflow-hidden shadow-sm">
                                <div className="bg-blue-500 text-white px-4 py-2 flex justify-between items-center">
                                    <h4 className="font-semibold relative">
                                        Installment
                                        {installments.length > 0 && (
                                            <span className="absolute -top-2 -right-5 bg-orange-500 text-white text-xs rounded-full h-5 w-5 flex items-center justify-center">
                                                {installments.length}
                                            </span>
                                        )}
                                    </h4>
                                    <button
                                        onClick={fetchPaymentHistory}
                                        className="bg-orange-400 text-white px-3 py-1 text-sm rounded-md hover:bg-orange-500"
                                    >
                                        Print / Cancel
                                    </button>
                                </div>
                                <div className="overflow-x-auto max-h-96">
                                    <table className="w-full text-sm">
                                        <thead className="bg-gray-100 sticky top-0">
                                            <tr className="bg-gray-100 sticky top-0">
                                                <th className="px-2 py-2 border w-12"></th>
                                                <th className="px-2 py-2 border w-12">Sr.</th>
                                                <th className="px-2 py-2 border text-left">Title</th>
                                                <th className="px-2 py-2 border text-left">Details</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {selectedStudent ? (
                                                filteredInstallments.length > 0 ? (
                                                    filteredInstallments.map((inst) => (
                                                        <InstallmentRow
                                                            key={inst.sr}
                                                            installment={inst}
                                                            isSelected={selectedIds.includes(inst.sr)}
                                                            onSelect={handleSelect}
                                                            isDisabled={!inst.paid && !isInstallmentSelectable(inst)}
                                                        />
                                                    ))
                                                ) : (
                                                    <tr>
                                                        <td colSpan={4} className="text-center p-4 text-gray-500">
                                                            No installments found for this fee type.
                                                        </td>
                                                    </tr>
                                                )
                                            ) : (
                                                <tr>
                                                    <td colSpan={4} className="text-center p-4 text-gray-500">
                                                        Please select a student to view installments.
                                                    </td>
                                                </tr>
                                            )}
                                        </tbody>
                                    </table>
                                </div>
                            </div>
                        </div>

                        {/* Right Column */}
                        <div className="lg:col-span-2 space-y-4">
                            <div className="border rounded-lg p-3 md:p-4 space-y-3 bg-gray-50/50 shadow-sm">
                                <div className="flex justify-between items-center max-md:flex-wrap max-md:gap-2">
                                    <h3 className="font-semibold text-gray-800">
                                        Fee Structure{' '}
                                        <a href="#" className="text-blue-500 text-sm font-normal hover:underline">
                                            Get Help
                                        </a>
                                    </h3>
                                    <div className="flex items-center max-md:w-full">
                                        <select
                                            value={selectedConcession}
                                            onChange={e => setSelectedConcession(e.target.value)}
                                            className="max-md:flex-1 max-md:min-w-0 max-md:py-2 text-sm border rounded-l-md p-1.5 focus:ring-violet-500 focus:border-violet-500"
                                            disabled={!selectedStudent}
                                        >
                                            <option value="0">Select Concession</option>
                                            {concessions
                                                .filter(c => c.show_in_payment)
                                                .map((c, idx) => (
                                                    <option key={idx} value={c.title}>{c.title}</option>
                                                ))}
                                        </select>
                                        <button
                                            onClick={handleApplyConcession}
                                            className="bg-green-500 text-white px-3 py-1.5 max-md:py-2 max-md:px-4 text-sm rounded-r-md hover:bg-green-600"
                                            disabled={!selectedStudent}
                                        >
                                            Apply
                                        </button>
                                    </div>
                                </div>
                                {/* Mobile (< md): selected installments as cards. Display only - same
                                    values, handlers and input binding as the table row below. */}
                                <div className="md:hidden space-y-2">
                                    {selectedItems.length > 0 ? (
                                        selectedItems.map(item => {
                                            const view = getInstallmentView(item);
                                            const itemConc = itemConcessions[item.sr] || 0;
                                            const maxPay = Math.max(0, view.calculatedDue - itemConc);
                                            const enteredPay = Number(itemPayAmounts[item.sr] || 0);
                                            const payingNow = Math.min(maxPay, Math.max(0, Number.isFinite(enteredPay) ? enteredPay : 0));
                                            const rowDueAfterPaying = Math.max(0, maxPay - payingNow);
                                            return (
                                                <div key={item.sr} className="bg-white border rounded-lg p-3 text-sm">
                                                    <div className="flex items-start justify-between gap-2">
                                                        <span className="font-medium text-gray-800">{item.title}</span>
                                                        <button
                                                            type="button"
                                                            onClick={() => handleSelect(item.sr)}
                                                            className="text-red-500 hover:text-red-700 text-xs font-bold w-9 h-9 -mt-1.5 -mr-1.5 flex items-center justify-center flex-shrink-0"
                                                            title="Remove from receipt"
                                                            aria-label={`Remove ${item.title} from receipt`}
                                                        >
                                                            ✕
                                                        </button>
                                                    </div>
                                                    <div className="grid grid-cols-3 gap-2 mt-1 text-xs text-gray-500">
                                                        <div>Payable<div className="text-sm text-gray-900 font-medium">{(view.netPayable ?? view.grossFee).toFixed(0)}</div></div>
                                                        <div>Paid<div className="text-sm text-gray-900 font-medium">{view.paidAmount.toFixed(0)}</div></div>
                                                        <div className="text-right">Due<div className="text-sm font-semibold text-red-600">{Math.round(rowDueAfterPaying * 100) / 100}</div></div>
                                                    </div>
                                                    <label className="flex items-center justify-between gap-3 mt-2 text-xs text-gray-600">
                                                        Paying now
                                                        <input
                                                            type="number"
                                                            inputMode="decimal"
                                                            min="0"
                                                            max={maxPay}
                                                            step="any"
                                                            value={itemPayAmounts[item.sr] ?? ''}
                                                            onChange={(e) => handleItemPayAmountChange(item, e.target.value)}
                                                            className="w-36 border border-gray-300 rounded px-3 py-2 text-right text-base font-semibold text-gray-900 focus:outline-none focus:ring-1 focus:ring-violet-500"
                                                            title={`Max allowed: ₹${maxPay}`}
                                                        />
                                                    </label>
                                                </div>
                                            );
                                        })
                                    ) : (
                                        <div className="border rounded-lg bg-white p-3 text-center text-sm text-gray-400">
                                            Select installments to pay
                                        </div>
                                    )}
                                </div>
                                <div className="overflow-x-auto max-md:hidden">
                                    <table className="w-full text-sm bg-white">
                                        <thead>
                                            <tr className="bg-gray-100">
                                                <th className="border p-2 w-10">
                                                    <button className="w-6 h-6 bg-green-500 text-white rounded hover:bg-green-600 flex items-center justify-center text-sm">
                                                        +
                                                    </button>
                                                </th>
                                                <th className="border p-2 text-left font-medium text-gray-600">Title</th>
                                                <th className="border p-2 text-right font-medium text-gray-600">Payable</th>
                                                <th className="border p-2 text-right font-medium text-gray-600">Paid</th>
                                                <th className="border p-2 text-right font-medium text-gray-600">Paying</th>
                                                <th className="border p-2 text-right font-medium text-gray-600">Due</th>
                                                <th className="border p-2 w-28 font-medium text-gray-600">+ Extra Charge</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {selectedItems.length > 0 ? (
                                                selectedItems.map(item => {
                                                    const view = getInstallmentView(item);
                                                    const itemConc = itemConcessions[item.sr] || 0;
                                                    const maxPay = Math.max(0, view.calculatedDue - itemConc);
                                                    const enteredPay = Number(itemPayAmounts[item.sr] || 0);
                                                    const payingNow = Math.min(maxPay, Math.max(0, Number.isFinite(enteredPay) ? enteredPay : 0));
                                                    const rowDueAfterPaying = Math.max(0, maxPay - payingNow);
                                                    return (
                                                        <tr key={item.sr}>
                                                            <td className="border p-2 text-center">
                                                                <button
                                                                    type="button"
                                                                    onClick={() => handleSelect(item.sr)}
                                                                    className="text-red-500 hover:text-red-700 text-xs font-bold"
                                                                    title="Remove from receipt"
                                                                >
                                                                    ✕
                                                                </button>
                                                            </td>
                                                            <td className="border p-2">{item.title}</td>
                                                            <td className="border p-2 text-right">{(view.netPayable ?? view.grossFee).toFixed(0)}</td>
                                                            <td className="border p-2 text-right">{view.paidAmount.toFixed(0)}</td>
                                                            <td className="border p-1.5 text-right">
                                                                <input
                                                                    type="number"
                                                                    min="0"
                                                                    max={maxPay}
                                                                    step="any"
                                                                    value={itemPayAmounts[item.sr] ?? ''}
                                                                    onChange={(e) => handleItemPayAmountChange(item, e.target.value)}
                                                                    className="w-24 border border-gray-300 rounded px-2 py-1 text-right font-semibold text-gray-900 focus:outline-none focus:ring-1 focus:ring-violet-500"
                                                                    title={`Max allowed: ₹${maxPay}`}
                                                                />
                                                            </td>
                                                            <td className="border p-2 text-right font-semibold text-red-600">
                                                                {Math.round(rowDueAfterPaying * 100) / 100}
                                                            </td>
                                                            <td className="border p-2"></td>
                                                        </tr>
                                                    );
                                                })
                                            ) : (
                                                <tr>
                                                    <td className="border p-2 h-8 text-center text-gray-400" colSpan={7}>
                                                        Select installments to pay
                                                    </td>
                                                </tr>
                                            )}
                                        </tbody>
                                    </table>
                                </div>
                                <div className="space-y-2 pt-4">
                                    <div className="flex justify-between items-center text-sm">
                                        <span className="text-gray-600">Amount</span>
                                        <span className="font-semibold text-gray-800">{amount.toLocaleString()}</span>
                                    </div>
                                    <div className="flex justify-between items-center text-sm">
                                        <span className="text-gray-600">Concession</span>
                                        <span className="font-semibold text-gray-800">
                                            {appliedConcession.toLocaleString()}
                                        </span>
                                    </div>
                                    <div className="flex justify-between items-center text-sm font-semibold border-t pt-2">
                                        <span className="text-gray-800">Payable(Amount - Concession)</span>
                                        <span className="font-semibold text-gray-800">{payable.toLocaleString()}</span>
                                    </div>
                                    <div className="flex justify-between items-center text-sm border-t pt-2">
                                        <span className="text-gray-600">Paid</span>
                                        <span className="font-semibold text-gray-800">
                                            {(Number(paidInput) || 0).toLocaleString()}
                                        </span>
                                    </div>
                                    <div className="flex justify-between items-center text-sm font-semibold text-red-600 border-t pt-2">
                                        <span>Due (Payable - Paid)</span>
                                        <span>{due.toLocaleString()}</span>
                                    </div>
                                </div>
                            </div>

                            <div className="border rounded-lg p-4 space-y-4 bg-gray-50/50 shadow-sm">
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div>
                                        <label className="block text-sm font-medium text-gray-700">Payment Mode*</label>
                                        <select
                                            value={paymentMode}
                                            onChange={e => setPaymentMode(e.target.value)}
                                            className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500"
                                        >
                                            <option>Cash</option>
                                            <option>CardSwap</option>
                                            <option>Online</option>
                                            <option>UPI</option>
                                            <option>Cheque</option>
                                        </select>
                                    </div>
                                    <div>
                                        <label className="block text-sm font-medium text-gray-700">Payment Date*</label>
                                        <input
                                            type="date"
                                            value={paymentDate}
                                            max={new Date().toISOString().split('T')[0]}
                                            //readOnly
                                            disabled={isParameterLoading || !allowBackdatedPayment}
                                            onChange={e => {
                                                const today = new Date().toISOString().split('T')[0];
                                                if (e.target.value > today) {
                                                    alert('Future date is not allowed. Please select today or a past date.');
                                                    setPaymentDate(today);
                                                    return;
                                                }
                                                setPaymentDate(e.target.value);
                                            }}
                                            className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500"
                                        />
                                    </div>
                                    <div>
                                        <label className="block text-sm font-medium text-gray-700">
                                            School Receipt No
                                        </label>
                                        <input
                                            type="text"
                                            value={schoolReceiptNo}
                                            onChange={e => setSchoolReceiptNo(e.target.value)}
                                            disabled={true}
                                            className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500"
                                        />
                                    </div>
                                    <div>
                                        <label className="block text-sm font-medium text-gray-700">Payment Note</label>
                                        <input
                                            type="text"
                                            value={paymentNote}
                                            maxLength={25}
                                            onChange={e => setPaymentNote(e.target.value)}
                                            className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500"
                                        />
                                    </div>
                                    {(paymentMode === 'CardSwap' || paymentMode === 'UPI' || paymentMode === 'Online') && (
                                        <>
                                            <div>
                                                <label className="block text-sm font-medium text-gray-700">
                                                    UPI/Card/Online Transaction ID*
                                                </label>
                                                <input
                                                    type="text"
                                                    value={transactionId}
                                                    onChange={e => setTransactionId(e.target.value)}
                                                    className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500"
                                                    placeholder="Enter UPI/Card/Online transaction ID"
                                                />
                                            </div>
                                            <div>
                                                <label className="block text-sm font-medium text-gray-700">
                                                    UPI/Card/Online Description*
                                                </label>
                                                <input
                                                    type="text"
                                                    value={transactionIdDescription}
                                                    required
                                                    onChange={e => setTransactionIdDescription(e.target.value)}
                                                    className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500"
                                                    placeholder="Enter UPI/Card/Online description"
                                                />
                                            </div>
                                        </>
                                    )}
                                    {(paymentMode === 'Cheque') && (
                                        <>
                                            <div>
                                                <label className="block text-sm font-medium text-gray-700">Cheque No*</label>
                                                <input type="text" value={chequeNo} onChange={e => setChequeNo(e.target.value)} required className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500" placeholder="Enter Cheque No" />
                                            </div>
                                            <div>
                                                <label className="block text-sm font-medium text-gray-700">Bank Name*</label>
                                                <input type="text" value={bankName} onChange={e => setBankName(e.target.value)} required className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500" placeholder="Enter Bank Name" />
                                            </div>
                                            <div>
                                                <label className="block text-sm font-medium text-gray-700">Cheque Date*</label>
                                                <input type="date" value={chequeDate} onChange={e => setChequeDate(e.target.value)} required className="mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-violet-500 focus:border-violet-500" />
                                            </div>
                                        </>
                                    )}
                                </div>
                                <div className="flex items-center">
                                    <input
                                        id="keep-details"
                                        type="checkbox"
                                        className="h-4 w-4 text-violet-600 border-gray-300 rounded focus:ring-violet-500"
                                    />
                                    <label htmlFor="keep-details" className="ml-2 block text-sm text-gray-900">
                                        Keep same payment detail for the next fee payment
                                    </label>
                                </div>
                                <div className="flex justify-end space-x-2 pt-2">
                                    <button
                                        onClick={handleTakeFee}
                                        disabled={!selectedStudent || isCollectingFee}
                                        className={`px-4 py-2 text-sm font-medium text-white rounded-md shadow-sm
                                            ${isCollectingFee
                                                ? 'bg-gray-400 cursor-not-allowed'
                                                : 'bg-violet-600 hover:bg-violet-700'
                                            }`}
                                    >
                                        {isCollectingFee ? 'Processing...' : 'Collect Fee'}
                                    </button>
                                    <button
                                        onClick={() => handleReset(false)}
                                        className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-200 rounded-md hover:bg-gray-300 shadow-sm focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-gray-400"
                                    >
                                        Reset
                                    </button>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            {showReceipt && receiptData && (
                <FeeReceipt onClose={handleCloseReceipt} receiptData={receiptData} />
            )}

            {showHistory && (
                <div className="fixed inset-0 bg-black bg-opacity-50 flex justify-center items-center max-sm:items-end z-50">
                    <div className="bg-white rounded-lg max-sm:rounded-b-none shadow-xl w-full max-w-4xl max-h-[90vh] max-sm:max-h-[92dvh] overflow-y-auto p-6 max-sm:p-3">
                        <div className="flex justify-between items-center mb-4 max-sm:flex-wrap max-sm:gap-2">
                            <h2 className="text-xl max-sm:text-base font-bold">
                                Payment History - {selectedStudent?.name} ({localStorage.getItem('academicYear')})
                            </h2>
                            <div className="flex items-center space-x-4">
                                <label className="flex items-center space-x-2 text-sm">
                                    <input
                                        type="checkbox"
                                        checked={showCancelled}
                                        onChange={e => setShowCancelled(e.target.checked)}
                                        className="h-4 w-4 text-violet-600 rounded border-gray-300"
                                    />
                                    <span>Show Cancelled</span>
                                </label>
                                <button
                                    onClick={closeHistoryModal}
                                    className="text-gray-500 hover:text-gray-700"
                                >
                                    ✕
                                </button>
                            </div>
                        </div>

                        {/* ── Admin-only notice banner ─────────────────────────────── */}
                        {!isAdmin && (
                            <div className="mb-3 flex items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-4 py-2 text-sm text-amber-800">
                                <svg
                                    xmlns="http://www.w3.org/2000/svg"
                                    className="h-4 w-4 shrink-0"
                                    viewBox="0 0 20 20"
                                    fill="currentColor"
                                >
                                    <path
                                        fillRule="evenodd"
                                        d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z"
                                        clipRule="evenodd"
                                    />
                                </svg>
                                Receipt cancellation is restricted to <strong className="mx-1">Administrators</strong> only.
                            </div>
                        )}
                        {/* ────────────────────────────────────────────────────────── */}

                        <div className="overflow-x-auto">
                        <table className="w-full text-sm text-left">
                            <thead className="bg-gray-100">
                                <tr>
                                    <th className="p-2">Receipt No</th>
                                    <th className="p-2">Academic Year</th>
                                    <th className="p-2">Date</th>
                                    <th className="p-2" colSpan={2}>Title</th>
                                    <th className="p-2 text-right">Amount</th>
                                    <th className="p-2 text-right">Concession</th>
                                    <th className="p-2">Mode</th>
                                    <th className="p-2">Status</th>
                                    <th className="p-2 text-center">Actions</th>
                                </tr>
                            </thead>
                            <tbody>
                                {Object.values(
                                    paymentHistory.reduce((acc: any, curr) => {
                                        if (!acc[curr.receipt_no]) acc[curr.receipt_no] = [];
                                        acc[curr.receipt_no].push(curr);
                                        return acc;
                                    }, {})
                                ).map((group: any) => {
                                    const first = group[0];

                                    const enrichedGroup = group.map((p: any) => {
                                        const match = installments.find(
                                            i => i.title === p.installment || i.title === `${p.installment} Fee`
                                        );
                                        return {
                                            ...p,
                                            gross_amount: getReceiptLineOpeningAmount(p),
                                            sr: match ? match.sr : 0,
                                        };
                                    });

                                    const groupedDetails = groupInstallments(enrichedGroup);
                                    const totalAmount = group.reduce(
                                        (sum: number, p: any) => sum + parseFloat(p.amount_paid),
                                        0
                                    );
                                    const totalConcession = group.reduce(
                                        (sum: number, p: any) => sum + parseFloat(p.concession_amount),
                                        0
                                    );

                                    const isCancelled = first.status === 'I';

                                    return (
                                        <tr
                                            key={first.receipt_no}
                                            className={`border-b hover:bg-gray-50 align-top ${isCancelled ? 'bg-red-50' : ''}`}
                                        >
                                            <td className="p-2">{first.receipt_no}</td>
                                            <td className="p-2">{first.academic_year}</td>
                                            <td className="p-2">{first.payment_date}</td>
                                            <td className="p-2" colSpan={2}>
                                                <div className="space-y-1">
                                                    {groupedDetails.map((g: any, i: number) => (
                                                        <div key={i} className="font-medium">{g.title}</div>
                                                    ))}
                                                </div>
                                            </td>
                                            <td className="p-2 text-right">₹{totalAmount.toLocaleString('en-IN')}</td>
                                            <td className="p-2 text-right">
                                                ₹{totalConcession.toLocaleString('en-IN')}
                                            </td>
                                            <td className="p-2">{first.mode}</td>
                                            <td className="p-2">
                                                {isCancelled ? (
                                                    <div className="text-red-600 font-semibold text-xs">
                                                        Cancelled
                                                        {first.cancel_reason && (
                                                            <div className="text-gray-500 font-normal italic">
                                                                {first.cancel_reason}
                                                            </div>
                                                        )}
                                                    </div>
                                                ) : (
                                                    <span className="text-green-600 font-semibold text-xs">Active</span>
                                                )}
                                            </td>
                                            <td className="p-2">
                                                <div className="flex justify-center space-x-2">
                                                    {/* Print – visible to everyone */}
                                                    <button
                                                        onClick={() => handlePrintHistoryReceipt(first.receipt_no)}
                                                        title="Print Receipt"
                                                        className="text-blue-600 hover:text-blue-800"
                                                    >
                                                        <PrinterIcon className="w-5 h-5" />
                                                    </button>

                                                    {/* ── Cancel – ADMIN ONLY ─────────────────────────── */}
                                                    {!isCancelled && (
                                                        isAdmin ? (
                                                            // Admin: active red trash button
                                                            <button
                                                                onClick={() => handleDeleteReceipt(first.receipt_no)}
                                                                title="Cancel Receipt"
                                                                className="text-red-600 hover:text-red-800"
                                                            >
                                                                <TrashIcon className="w-5 h-5" />
                                                            </button>
                                                        ) : (
                                                            // Non-admin: greyed-out, non-interactive icon with tooltip
                                                            <span
                                                                title="Only administrators can cancel receipts"
                                                                className="text-gray-300 cursor-not-allowed"
                                                            >
                                                                <TrashIcon className="w-5 h-5" />
                                                            </span>
                                                        )
                                                    )}
                                                    {/* ────────────────────────────────────────────────── */}
                                                </div>
                                            </td>
                                        </tr>
                                    );
                                })}
                                {paymentHistory.length === 0 && (
                                    <tr>
                                        <td colSpan={9} className="p-4 text-center text-gray-500">
                                            No payments found.
                                        </td>
                                    </tr>
                                )}
                            </tbody>
                        </table>
                        </div>
                        <div className="mt-4 flex justify-end">
                            <button
                                onClick={closeHistoryModal}
                                className="px-4 py-2 bg-gray-200 rounded hover:bg-gray-300"
                            >
                                Close
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};

export default TakeFee;