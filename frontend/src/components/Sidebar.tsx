import React from 'react';
import {
  DashboardIcon, AcademicIcon, FinancialIcon, AdministrationIcon, SetupIcon, HeadphoneIcon, UserIcon, MenuIcon
} from './icons';
import { Page } from "../App";
import Learnspacelogo from '../images/Learnspacelogo.png';


interface SidebarProps {
  isOpen: boolean;
  toggleSidebar: () => void;
  navigateTo: (page: Page) => void;
  currentPage: Page;
}

// FIX: Explicitly type `navCategories` to ensure `cat.page` is of type `Page`.
const navCategories: { title: string; icon: React.ReactNode; page: Page }[] = [
  { title: 'Dashboard', icon: <DashboardIcon className="w-5 h-5" />, page: 'dashboard' },
  { title: 'Hifz Rewards', icon: <AcademicIcon className="w-5 h-5" />, page: 'hifz-rewards' },
  { title: 'Academic', icon: <AcademicIcon className="w-5 h-5" />, page: 'academic' },
  { title: 'Financial', icon: <FinancialIcon className="w-5 h-5" />, page: 'fee' },
  { title: 'Administration', icon: <AdministrationIcon className="w-5 h-5" />, page: 'administration' },
  { title: 'Setup Your School', icon: <SetupIcon className="w-5 h-5" />, page: 'setup' },
];

const Sidebar: React.FC<SidebarProps> = ({ isOpen, toggleSidebar, navigateTo, currentPage }) => {
  const user = JSON.parse(localStorage.getItem('user') || '{}');
  const isTeacher = user?.role === 'Teacher';

  const visibleCategories = navCategories.filter((cat) => {
    if (isTeacher) {
      return cat.page === 'administration' ||
        cat.page === 'dashboard' ||
        cat.page === 'hifz-rewards';
    }
    return cat.page !== 'hifz-rewards';
  });

  return (
    <>
    {/* Mobile only: tap-outside backdrop for the off-canvas drawer */}
    {isOpen && (
      <div className="fixed inset-0 z-[51] bg-black/40 md:hidden" onClick={toggleSidebar} aria-hidden="true" />
    )}
    <aside className={`flex-shrink-0 bg-white border-r border-gray-200 flex flex-col transition-all duration-300 ${isOpen ? 'w-64' : 'w-0 overflow-hidden md:w-20'} fixed inset-y-0 left-0 z-[52] shadow-xl md:shadow-none md:inset-auto md:relative md:h-full md:z-auto`}>
      <div className="flex items-center justify-between h-16 px-4 border-b">
        <span className={`font-semibold text-violet-700 ${!isOpen && 'md:hidden'}`}>Menu</span>
        <button onClick={toggleSidebar} className="p-2 rounded-md hover:bg-gray-100 focus:outline-none" aria-label="Toggle menu">
          <MenuIcon className="w-6 h-6 text-gray-600" />
        </button>
      </div>

      <div className="flex items-center gap-2 justify-center">

        {/* Permanent Logo */}
        <img
          src={Learnspacelogo}
          alt="LearnSpace Logo"
          className="w-18 h-12 object-contain flex-shrink-0"
        />
      </div>
      <nav className="flex-1 px-2 space-y-1 overflow-y-auto">
        {visibleCategories.map((cat) => (
          <a
            key={cat.title}
            href="#"
            onClick={(e) => { e.preventDefault(); navigateTo(cat.page); }}
            className={`flex items-center px-2 py-3 md:p-2 text-sm font-medium rounded-md group ${cat.page === currentPage ? 'bg-green-100 text-green-800' : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900'}`}
          >
            {cat.icon}
            <span className={`ml-3 whitespace-nowrap ${!isOpen && 'md:hidden'}`}>{cat.title}</span>
          </a>
        ))}

        <div className={`pt-4 mt-4 border-t border-gray-200 ${!isOpen && 'md:hidden'}`}>
          <a
            href="#"
            onClick={(e) => { e.preventDefault(); navigateTo('staff-support'); }}
            className={`flex items-center px-2 py-3 md:p-2 text-sm font-medium rounded-md ${currentPage === 'staff-support' ? 'bg-green-100 text-green-800' : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900'}`}
          >
            <HeadphoneIcon className="w-5 h-5" />
            <span className="ml-3">StaffSupport</span>
          </a>
          <a href="#" onClick={(e) => { e.preventDefault(); navigateTo('profile'); }} className="flex items-center px-2 py-3 md:p-2 text-sm font-medium text-gray-600 rounded-md hover:bg-gray-100 hover:text-gray-900">
            <UserIcon className="w-5 h-5" />
            <span className="ml-3">My Details</span>
          </a>
        </div>
      </nav>
    </aside>
    </>
  );
};

export default Sidebar;