import React, { useState, useEffect } from 'react';
import { ChevronDownIcon, UserIcon, LogoutIcon, MenuIcon, ArrowBackIcon, ArrowForwardIcon, HomeIcon } from './icons';
import { Page } from '../App';
import api from '../api';
import HifzAcademylogo from '../images/HifzAcademylogo.png';

interface HeaderProps {
  toggleSidebar: () => void;
  navigateTo: (page: Page) => void;
  onLogout: () => void;
  goBack: () => void;
  goForward: () => void;
  canGoBack: boolean;
  canGoForward: boolean;
}



const Header: React.FC<HeaderProps> = ({ toggleSidebar, navigateTo, onLogout, goBack, goForward, canGoBack, canGoForward }) => {
  const user = JSON.parse(localStorage.getItem('user') || '{}');
  const hasGlobalBranchAccess = user?.role === 'Director' || user?.branch === 'All' || user?.branch === 'All Branches' || user?.branch === 'AllBranches';

  const [yearDropdownOpen, setYearDropdownOpen] = useState(false);
  const [profileDropdownOpen, setProfileDropdownOpen] = useState(false);
  const [branchDropdownOpen, setBranchDropdownOpen] = useState(false);

  // State for Location and Branch Logic
  const [locationDropdownOpen, setLocationDropdownOpen] = useState(false);
  const [selectedLocation, setSelectedLocation] = useState(localStorage.getItem('currentLocation') || 'All');
  const [allBranchesData, setAllBranchesData] = useState<any[]>([]);
  const [dynamicBranchOptions, setDynamicBranchOptions] = useState<string[]>([]); // Unused but kept for reference

  // Dynamic Locations State
  const [locationData, setLocationData] = useState<any[]>([]);

  // Initialize selected location on mount
  useEffect(() => {
    if (user?.username) {
      // Fetch allowed branches for user with metadata
      api.get('/branches').then(res => {
        if (res.data.branches) {
          setAllBranchesData(res.data.branches);
        }
      }).catch(err => console.error("Header branch fetch error:", err));
    }
  }, []); // Run once

  // Calculate Branch Options based on Location
  let branchOptions: string[] = user?.allowed_branches?.map((b: any) => b.branch_name) || [];

  if (hasGlobalBranchAccess && allBranchesData.length > 0) {
    if (selectedLocation === 'All') {
      branchOptions = allBranchesData.map(b => b.branch_name);
      branchOptions = ["All", ...branchOptions];
    } else {
      const filtered = allBranchesData.filter(b => {
        const code = (b.location_code || '').toUpperCase();
        const locObj = locationData.find((l: any) => l.code.toUpperCase() === code);
        const name = locObj ? locObj.name : 'Hyderabad';
        return name === selectedLocation;
      });
      branchOptions = filtered.map(b => b.branch_name);
      if (branchOptions.length > 1) {
        branchOptions = ["Select Branch", ...branchOptions];
      } else if (branchOptions.length === 0) {
        branchOptions = [];
      }
    }
  } else if (!hasGlobalBranchAccess && allBranchesData.length > 0) {
    branchOptions = allBranchesData.map(b => b.branch_name);
    if (branchOptions.length === 0 && user?.branch) {
      branchOptions = [user.branch];
    }
  } else {
    if (branchOptions.length === 0) {
      if (user?.branch) branchOptions = [user.branch];
      if (hasGlobalBranchAccess) branchOptions = ["All", ...branchOptions];
    }
    const hasMultiple = branchOptions.length > 1;
    const canViewAll = branchOptions.includes("All") || hasGlobalBranchAccess;
    if (hasMultiple && !branchOptions.includes("All Branches") && canViewAll) {
      branchOptions = ["All Branches", ...branchOptions.filter((b: string) => b !== 'All')];
    }
  }

  const showDropdown = user && (hasGlobalBranchAccess || branchOptions.length > 1);

  const [selectedYear, setSelectedYear] = useState(localStorage.getItem('academicYear') || '');
  const [currentBranch, setCurrentBranch] = useState(() => {
    const stored = localStorage.getItem('currentBranch');
    if (!hasGlobalBranchAccess && (stored === 'All' || stored === 'All Branches' || !stored)) {
      if (user?.branch) {
        localStorage.setItem('currentBranch', user.branch);
        return user.branch;
      }
    }
    return stored || user?.branch || 'All';
  });

  const handleYearChange = (year: string) => {
    localStorage.setItem('academicYear', year);
    setSelectedYear(year);
    setYearDropdownOpen(false);
    window.location.reload();
  };

  const handleLocationChange = (loc: string) => {
    localStorage.setItem('currentLocation', loc);
    setSelectedLocation(loc);
    setLocationDropdownOpen(false);

    // Auto-select first branch for this location
    let newBranch = 'All';
    if (loc !== 'All' && allBranchesData.length > 0) {
      const filtered = allBranchesData.filter(b => {
        const code = (b.location_code || '').toUpperCase();

        // Dynamic Lookup
        const locObj = locationData.find((l: any) => l.code.toUpperCase() === code);
        const name = locObj ? locObj.name : 'Hyderabad';

        return name === loc;
      });
      if (filtered.length > 0) {
        newBranch = filtered[0].branch_name;
      }
    } else {
      newBranch = 'All';
    }

    localStorage.setItem('currentBranch', newBranch);
    setCurrentBranch(newBranch);

    window.location.reload();
  };

  const handleBranchChange = (branchCode: string) => {
    // If "All Branches" is selected (in Hyderabad context), it essentially means branch="All" 
    // but the backend might interpret "All" as GLOBAL All.
    // However, backend logic (e.g. ClassFeeStructure) checks location too if branch is All.
    // So if Location=Hyderabad and Branch=All, backend should handle it (I verified some backend logic uses location filter).

    const val = branchCode === 'All Branches' ? 'All' : branchCode;
    localStorage.setItem('currentBranch', val);
    setCurrentBranch(val);
    setBranchDropdownOpen(false);
    window.location.reload();
  };

  // Dynamic Academic Years
  const [academicYearOptions, setAcademicYearOptions] = useState<string[]>([]);

  useEffect(() => {
    api.get('/org/academic-years')
      .then(res => {
        const yearsList = res.data.academic_years || [];
        setAcademicYearOptions(yearsList.map((y: any) => y.name));

        // Auto-select first year if localStorage is empty
        const storedYear = localStorage.getItem('academicYear');
        if (!storedYear && yearsList.length > 0) {
          const firstYear = yearsList[0].name;
          // 1. Define the year you want as default
          const targetYear = '2026-2027';

          // 2. Check if the target year actually exists in the API response
          const hasTargetYear = yearsList.some((y: any) => y.name === targetYear);

          // 3. Use the target year if found, otherwise fallback to the first item in the array
          const defaultYear = hasTargetYear ? targetYear : yearsList[0].name;
          localStorage.setItem('academicYear', defaultYear);
          setSelectedYear(defaultYear);
        }
      })
      .catch(err => console.error("Failed to load academic years in Header", err));
  }, []);

  const years = academicYearOptions.length > 0 ? academicYearOptions : [];

  // Dynamic Locations
  const [locationList, setLocationList] = useState<string[]>(['All']);

  useEffect(() => {
    // Fetch Locations if global branch access
    if (hasGlobalBranchAccess) {
      api.get('/org/locations')
        .then(res => {
          const locs = res.data.locations || [];
          setLocationData(locs);
          const names = locs.map((l: any) => l.name);
          setLocationList(['All', ...names]);
        })
        .catch(err => console.error("Failed to load locations in Header", err));
    }
  }, [hasGlobalBranchAccess]);

  return (
    <header className="bg-[#009746] text-white shadow-lg z-50 relative">
      <nav className="container-fluid mx-auto px-2 lg:px-4">
        {/* ... (existing nav structure) ... */}
        <div className="flex flex-wrap lg:flex-nowrap items-center justify-start lg:justify-between gap-x-1 pb-1.5 lg:pb-0 lg:gap-x-0 lg:h-16">
          <div className="flex items-center h-14 lg:h-auto order-1 lg:order-none flex-shrink-0">
            {/* ... (existing sidebar toggle and logo) ... */}
            <button onClick={toggleSidebar} className="text-white hover:bg-green-600 p-2 rounded-md focus:outline-none md:hidden mr-1" aria-label="Open menu">
              <MenuIcon className="w-6 h-6" />
            </button>
            <a href="#" onClick={() => navigateTo('dashboard')} className="flex items-center space-x-3">
              <img src={HifzAcademylogo} alt="MS Education Academy Logo" className="h-9 lg:h-12" />
            </a>
            <div className="hidden md:flex items-center ml-4">

            </div>
          </div>

          {/* Mobile only: forces the branch / year selectors onto a second row */}
          <div className="basis-full h-0 order-3 lg:hidden" aria-hidden="true" />

          {/* Mobile: `contents` lets each control sit in the two-row header; md+: original single row */}
          <div className="contents lg:flex lg:items-center lg:space-x-4">

            {/* Location Dropdown (Global Access Only) */}
            {hasGlobalBranchAccess && (
              <div className="relative order-4 lg:order-none lg:mr-2">
                <button
                  onClick={() => setLocationDropdownOpen(!locationDropdownOpen)}
                  onBlur={() => setTimeout(() => setLocationDropdownOpen(false), 200)}
                  className="flex items-center space-x-1 hover:bg-green-600 max-lg:bg-green-700/40 px-2 py-1.5 lg:p-2 rounded-md focus:outline-none text-xs min-[400px]:text-sm lg:text-base"
                >
                  <span className="font-semibold max-lg:truncate max-w-[96px] sm:max-w-[160px] lg:max-w-none">{selectedLocation === 'All' ? 'All Locations' : selectedLocation}</span>
                  <ChevronDownIcon className="w-4 h-4 flex-shrink-0" />
                </button>
                {locationDropdownOpen && (
                  <ul className="absolute left-0 lg:left-auto lg:right-0 mt-2 w-48 bg-white rounded-md shadow-lg py-1 z-30 text-gray-700">
                    {locationList.map(loc => (
                      <li key={loc}>
                        <a
                          href="#"
                          onClick={(e) => { e.preventDefault(); handleLocationChange(loc); }}
                          className={`block px-4 py-3 lg:py-2 text-sm hover:bg-gray-100 ${selectedLocation === loc ? 'font-bold text-green-700 bg-green-100' : ''}`}
                        >
                          {loc === 'All' ? 'All Locations' : loc}
                        </a>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* Branch Dropdown */}
            {showDropdown ? (
              <div className="relative order-4 lg:order-none">
                <button
                  onClick={() => setBranchDropdownOpen(!branchDropdownOpen)}
                  onBlur={() => setTimeout(() => setBranchDropdownOpen(false), 200)}
                  className="flex items-center space-x-1 hover:bg-green-600 max-lg:bg-green-700/40 px-2 py-1.5 lg:p-2 rounded-md focus:outline-none text-xs min-[400px]:text-sm lg:text-base"
                >
                  <span className="font-semibold max-lg:truncate max-w-[110px] sm:max-w-[180px] lg:max-w-none">{currentBranch === 'All' ? 'All Branches' : currentBranch}</span>
                  <ChevronDownIcon className="w-4 h-4 flex-shrink-0" />
                </button>
                {branchDropdownOpen && (
                  <ul className="absolute left-0 lg:left-auto lg:right-0 mt-2 w-48 bg-white rounded-md shadow-lg py-1 z-30 text-gray-700 max-h-60 overflow-auto">
                    {branchOptions.map((branch: string) => (
                      <li key={branch}>
                        <a
                          href="#"
                          onClick={(e) => { e.preventDefault(); handleBranchChange(branch === 'All Branches' ? 'All' : branch); }}
                          className={`block px-4 py-3 lg:py-2 text-sm hover:bg-gray-100 ${currentBranch === (branch === 'All Branches' ? 'All' : branch) ? 'font-bold text-green-700' : ''}`}
                        >
                          {branch}
                        </a>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : (
              // Single Branch Display
              <div className="flex items-center space-x-1 px-1.5 py-1.5 lg:p-2 rounded-md text-xs min-[400px]:text-sm lg:text-base min-w-0 order-4 lg:order-none">
                <span className="font-semibold max-lg:truncate max-w-[110px] sm:max-w-[180px] lg:max-w-none">{currentBranch === 'All' ? 'All Branches' : currentBranch}</span>
              </div>
            )}

            {/* Year Dropdown */}
            <div className="relative order-4 lg:order-none">
              <button
                onClick={() => setYearDropdownOpen(!yearDropdownOpen)}
                onBlur={() => setTimeout(() => setYearDropdownOpen(false), 150)}
                className="flex items-center space-x-1 hover:bg-green-600 max-lg:bg-green-700/40 px-2 py-1.5 lg:p-2 rounded-md focus:outline-none text-xs min-[400px]:text-sm lg:text-base"
              >
                <span className="max-lg:whitespace-nowrap">{selectedYear}</span>
                <ChevronDownIcon className="w-4 h-4 flex-shrink-0" />
              </button>
              {yearDropdownOpen && (
                <ul className="absolute right-0 mt-2 w-40 bg-white rounded-md shadow-lg py-1 z-30 text-gray-700">
                  {years.map(year => (
                    <li key={year}>
                      <a
                        href="#"
                        onClick={(e) => { e.preventDefault(); handleYearChange(year); }}
                        className="block px-4 py-3 lg:py-2 text-sm hover:bg-gray-100"
                      >
                        {year}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </div>




            {/* Profile Dropdown */}
            <div className="relative order-2 lg:order-none ml-auto">
              <button
                onClick={() => setProfileDropdownOpen(!profileDropdownOpen)}
                onBlur={() => setTimeout(() => setProfileDropdownOpen(false), 150)}
                className="flex items-center space-x-2 focus:outline-none hover:bg-green-600 p-1 rounded-md"
              >
                <img src="https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQpve8QCCPBiCCxagjx5ei3qUSB_7UyDEepfg&s" alt="Profile" className="w-7 h-7 lg:w-8 lg:h-8 rounded-full object-cover flex-shrink-0" />
                <span className="hidden lg:inline">{JSON.parse(localStorage.getItem('user') || '{}').username || 'User'}</span>
                <ChevronDownIcon className="w-4 h-4 flex-shrink-0" />
              </button>
              {profileDropdownOpen && (
                <ul className="absolute right-0 mt-2 w-48 bg-white rounded-md shadow-lg py-1 z-30 text-gray-700">
                  <li>
                    <a href="#" onClick={(e) => { e.preventDefault(); navigateTo('profile'); setProfileDropdownOpen(false); }} className="flex items-center px-4 py-3 lg:py-2 text-sm hover:bg-gray-100">
                      <UserIcon className="w-4 h-4 mr-2" /> Profile
                    </a>
                  </li>
                  <li>
                    <button onClick={onLogout} className="w-full text-left flex items-center px-4 py-3 lg:py-2 text-sm text-gray-700 hover:bg-gray-100 focus:outline-none">
                      <LogoutIcon className="w-4 h-4 mr-2" /> Logout
                    </button>
                  </li>
                </ul>
              )}
            </div>
          </div>
        </div>
      </nav>
    </header>
  );
};

export default Header;