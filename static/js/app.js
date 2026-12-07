// SplitMate Core Frontend Interactions
(function () {
  // Attach Django CSRF token to every HTMX request
  document.addEventListener('htmx:configRequest', function (event) {
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    if (csrfMeta) {
      event.detail.headers['X-CSRFToken'] = csrfMeta.getAttribute('content');
    }
  });

  // Re-initialize Lucide icons after HTMX swaps
  document.addEventListener('htmx:afterSwap', function () {
    if (window.lucide) {
      window.lucide.createIcons();
    }
  });

  document.addEventListener('DOMContentLoaded', function () {
    if (window.lucide) {
      window.lucide.createIcons();
    }

    // Mobile Sidebar Drawer
    const sidebar = document.getElementById('mobile-sidebar');
    const backdrop = document.getElementById('mobile-sidebar-backdrop');
    const openBtn = document.getElementById('open-sidebar-btn');
    const closeBtn = document.getElementById('close-sidebar-btn');

    function openSidebar() {
      if (!sidebar || !backdrop) return;
      backdrop.classList.remove('hidden');
      sidebar.classList.remove('-translate-x-full');
      document.body.classList.add('overflow-hidden');
    }
    function closeSidebar() {
      if (!sidebar || !backdrop) return;
      sidebar.classList.add('-translate-x-full');
      backdrop.classList.add('hidden');
      document.body.classList.remove('overflow-hidden');
    }
    if (openBtn) openBtn.addEventListener('click', openSidebar);
    if (closeBtn) closeBtn.addEventListener('click', closeSidebar);
    if (backdrop) backdrop.addEventListener('click', closeSidebar);

    // Dropdown toggles (notifications & profile)
    document.querySelectorAll('[data-dropdown-toggle]').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        const targetId = btn.getAttribute('data-dropdown-toggle');
        const panel = document.getElementById(targetId);
        document.querySelectorAll('[data-dropdown-panel]').forEach(function (other) {
          if (other.id !== targetId) other.classList.add('hidden');
        });
        if (panel) panel.classList.toggle('hidden');
      });
    });

    document.addEventListener('click', function () {
      document.querySelectorAll('[data-dropdown-panel]').forEach(function (panel) {
        panel.classList.add('hidden');
      });
    });
    document.querySelectorAll('[data-dropdown-panel]').forEach(function (panel) {
      panel.addEventListener('click', function (e) {
        e.stopPropagation();
      });
    });

    // Auto-dismiss toasts after 4.5s
    document.querySelectorAll('[data-toast]').forEach(function (toast) {
      const close = toast.querySelector('[data-toast-close]');
      const dismiss = function () {
        toast.style.opacity = '0';
        toast.style.transform = 'translateY(-6px)';
        toast.style.transition = 'all 180ms ease';
        setTimeout(function () { toast.remove(); }, 200);
      };
      if (close) close.addEventListener('click', dismiss);
      setTimeout(dismiss, 4500);
    });

    // Reusable Premium Confirmation Modal
    const confirmModal = document.getElementById('confirm-modal');
    const confirmTitle = document.getElementById('confirm-modal-title');
    const confirmMsg = document.getElementById('confirm-modal-message');
    const confirmAccept = document.getElementById('confirm-modal-accept');
    const confirmCancel = document.getElementById('confirm-modal-cancel');
    let pendingForm = null;

    document.addEventListener('submit', function (e) {
      const form = e.target;
      if (form && form.hasAttribute('data-confirm') && !form.dataset.confirmed) {
        e.preventDefault();
        pendingForm = form;
        if (confirmTitle) confirmTitle.textContent = form.getAttribute('data-confirm-title') || 'Confirm action';
        if (confirmMsg) confirmMsg.textContent = form.getAttribute('data-confirm') || 'Are you sure you want to continue?';
        if (confirmAccept) confirmAccept.textContent = form.getAttribute('data-confirm-btn') || 'Confirm';
        if (confirmModal) {
          confirmModal.classList.remove('hidden');
          confirmModal.classList.add('flex');
        }
      }
    });

    function closeConfirmModal() {
      if (confirmModal) {
        confirmModal.classList.add('hidden');
        confirmModal.classList.remove('flex');
      }
      pendingForm = null;
    }

    if (confirmCancel) confirmCancel.addEventListener('click', closeConfirmModal);
    if (confirmModal) {
      confirmModal.addEventListener('click', function (e) {
        if (e.target === confirmModal) closeConfirmModal();
      });
    }
    if (confirmAccept) {
      confirmAccept.addEventListener('click', function () {
        if (pendingForm) {
          pendingForm.dataset.confirmed = 'true';
          pendingForm.submit();
        }
      });
    }
  });
})();
