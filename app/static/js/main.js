/**
 * SpendWise — Main Client Script
 * Handles application shell navigation, responsive sidebar drawer,
 * collapse/expand toggling, persistence, and keyboard accessibility.
 */

document.addEventListener('DOMContentLoaded', () => {
    // -----------------------------------------------------------------------
    // Element References
    // -----------------------------------------------------------------------
    const appShell = document.getElementById('app-shell');
    const appSidebar = document.getElementById('app-sidebar');
    const sidebarToggleBtn = document.getElementById('sidebar-toggle-btn');
    const mobileMenuBtn = document.getElementById('mobile-menu-btn');
    const sidebarBackdrop = document.getElementById('sidebar-backdrop');
    const navLinks = document.querySelectorAll('.sidebar-nav a');

    // If not in authenticated app shell, exit early
    if (!appSidebar) {
        return;
    }

    const COLLAPSE_KEY = 'spendwise_sidebar_collapsed';

    // -----------------------------------------------------------------------
    // 1. Desktop Sidebar State (Expanded vs Collapsed)
    // -----------------------------------------------------------------------
    const updateToggleState = (isCollapsed) => {
        if (!sidebarToggleBtn) return;
        const label = isCollapsed ? 'Expand sidebar' : 'Collapse sidebar';
        sidebarToggleBtn.setAttribute('aria-label', label);
        sidebarToggleBtn.setAttribute('title', label);
    };

    // Restore desktop collapsed preference from localStorage
    const savedCollapseState = localStorage.getItem(COLLAPSE_KEY);
    if (savedCollapseState === 'true' && window.innerWidth >= 1024) {
        appSidebar.classList.add('app-sidebar--collapsed');
        if (appShell) {
            appShell.classList.add('app-shell--collapsed');
        }
        updateToggleState(true);
    }

    if (sidebarToggleBtn) {
        sidebarToggleBtn.addEventListener('click', () => {
            const isCurrentlyCollapsed = appSidebar.classList.toggle('app-sidebar--collapsed');
            if (appShell) {
                appShell.classList.toggle('app-shell--collapsed', isCurrentlyCollapsed);
            }
            updateToggleState(isCurrentlyCollapsed);
            localStorage.setItem(COLLAPSE_KEY, isCurrentlyCollapsed ? 'true' : 'false');
        });
    }

    // -----------------------------------------------------------------------
    // 2. Mobile Off-Canvas Drawer (< 1024px)
    // -----------------------------------------------------------------------
    const openMobileDrawer = () => {
        appSidebar.classList.add('app-sidebar--open');
        if (sidebarBackdrop) {
            sidebarBackdrop.classList.add('sidebar-backdrop--active');
        }
        if (mobileMenuBtn) {
            mobileMenuBtn.setAttribute('aria-expanded', 'true');
        }
        document.body.classList.add('sidebar-open-scroll-lock');
    };

    const closeMobileDrawer = () => {
        appSidebar.classList.remove('app-sidebar--open');
        if (sidebarBackdrop) {
            sidebarBackdrop.classList.remove('sidebar-backdrop--active');
        }
        if (mobileMenuBtn) {
            mobileMenuBtn.setAttribute('aria-expanded', 'false');
        }
        document.body.classList.remove('sidebar-open-scroll-lock');
    };

    if (mobileMenuBtn) {
        mobileMenuBtn.addEventListener('click', () => {
            const isOpen = appSidebar.classList.contains('app-sidebar--open');
            if (isOpen) {
                closeMobileDrawer();
            } else {
                openMobileDrawer();
            }
        });
    }

    if (sidebarBackdrop) {
        sidebarBackdrop.addEventListener('click', () => {
            closeMobileDrawer();
        });
    }

    // Close on Escape key press and restore focus to mobile menu button
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' || e.keyCode === 27) {
            if (appSidebar.classList.contains('app-sidebar--open')) {
                closeMobileDrawer();
                if (mobileMenuBtn) {
                    mobileMenuBtn.focus();
                }
            }
        }
    });

    // Auto-close drawer on link click when on mobile/tablet viewport
    navLinks.forEach((link) => {
        link.addEventListener('click', () => {
            if (window.innerWidth < 1024 && appSidebar.classList.contains('app-sidebar--open')) {
                closeMobileDrawer();
            }
        });
    });

    // Clean up mobile drawer state if viewport expands beyond mobile breakpoint
    window.addEventListener('resize', () => {
        if (window.innerWidth >= 1024 && appSidebar.classList.contains('app-sidebar--open')) {
            closeMobileDrawer();
        }
    });
});
