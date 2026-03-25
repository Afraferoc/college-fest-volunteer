/* ========================================
   VOLUNTEER HUB — Main JavaScript
======================================== */

document.addEventListener('DOMContentLoaded', () => {

  // ─── Page Enter Animation ───────────────────────
  document.body.classList.add('page-enter');

  // ─── Sidebar Toggle (Desktop) ───────────────────
  const sidebarToggleBtn = document.getElementById('sidebarToggle');
  const sidebar = document.getElementById('sidebar');
  if (sidebarToggleBtn && sidebar) {
    sidebarToggleBtn.addEventListener('click', () => {
      sidebar.classList.toggle('collapsed');
      const icon = sidebarToggleBtn.querySelector('span');
      if (icon) icon.textContent = sidebar.classList.contains('collapsed') ? '›' : '‹';
    });
  }

  // ─── Sidebar Toggle (Mobile) ────────────────────
  const hamburger = document.getElementById('hamburger');
  const mobileSidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebarOverlay');

  if (hamburger && mobileSidebar) {
    hamburger.addEventListener('click', () => {
      mobileSidebar.classList.toggle('mobile-open');
      if (sidebarOverlay) sidebarOverlay.classList.toggle('active');
    });
  }
  if (sidebarOverlay) {
    sidebarOverlay.addEventListener('click', () => {
      if (mobileSidebar) mobileSidebar.classList.remove('mobile-open');
      sidebarOverlay.classList.remove('active');
    });
  }

  // ─── Flash Message Auto-dismiss ─────────────────
  const alerts = document.querySelectorAll('.alert[data-autodismiss]');
  alerts.forEach(alert => {
    setTimeout(() => {
      alert.style.transition = 'opacity 0.5s ease, max-height 0.5s ease';
      alert.style.opacity = '0';
      alert.style.maxHeight = '0';
      alert.style.padding = '0';
      alert.style.marginBottom = '0';
      setTimeout(() => alert.remove(), 500);
    }, 4000);
  });

  // ─── Modal System ────────────────────────────────
  // Open
  document.querySelectorAll('[data-modal-open]').forEach(trigger => {
    trigger.addEventListener('click', () => {
      const id = trigger.dataset.modalOpen;
      const overlay = document.getElementById(id);
      if (overlay) overlay.classList.add('active');
    });
  });
  // Close
  document.querySelectorAll('[data-modal-close]').forEach(btn => {
    btn.addEventListener('click', () => {
      btn.closest('.modal-overlay')?.classList.remove('active');
    });
  });
  // Close on overlay click
  document.querySelectorAll('.modal-overlay').forEach(overlay => {
    overlay.addEventListener('click', e => {
      if (e.target === overlay) overlay.classList.remove('active');
    });
  });
  // ESC key
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.modal-overlay.active').forEach(o => o.classList.remove('active'));
    }
  });

  // ─── Form Validation ─────────────────────────────
  const forms = document.querySelectorAll('form[data-validate]');
  forms.forEach(form => {
    form.addEventListener('submit', e => {
      let isValid = true;
      form.querySelectorAll('[required]').forEach(field => {
        const errorEl = document.getElementById(field.id + '-error');
        if (!field.value.trim()) {
          isValid = false;
          field.style.borderColor = 'var(--red)';
          if (errorEl) { errorEl.textContent = 'This field is required.'; errorEl.classList.add('show'); }
        } else {
          field.style.borderColor = '';
          if (errorEl) errorEl.classList.remove('show');
        }
        // Email validation
        if (field.type === 'email' && field.value && !/\S+@\S+\.\S+/.test(field.value)) {
          isValid = false;
          field.style.borderColor = 'var(--red)';
          if (errorEl) { errorEl.textContent = 'Enter a valid email address.'; errorEl.classList.add('show'); }
        }
        // Password match
        if (field.id === 'confirm_password') {
          const pw = document.getElementById('password');
          if (pw && field.value !== pw.value) {
            isValid = false;
            field.style.borderColor = 'var(--red)';
            if (errorEl) { errorEl.textContent = 'Passwords do not match.'; errorEl.classList.add('show'); }
          }
        }
      });
      if (!isValid) e.preventDefault();
    });
    // Live clearing
    form.querySelectorAll('[required]').forEach(field => {
      field.addEventListener('input', () => {
        field.style.borderColor = '';
        const errorEl = document.getElementById(field.id + '-error');
        if (errorEl) errorEl.classList.remove('show');
      });
    });
  });

  // ─── Dynamic Role Fields (Create Activity) ───────
  const rolesContainer = document.getElementById('rolesContainer');
  const addRoleBtn = document.getElementById('addRoleBtn');
  if (addRoleBtn && rolesContainer) {
    addRoleBtn.addEventListener('click', () => {
      const row = document.createElement('div');
      row.className = 'role-input-row';
      row.innerHTML = `
        <input type="text" name="role_name[]" class="form-control" placeholder="Role (e.g. Photography)" required>
        <input type="number" name="role_count[]" class="form-control" placeholder="Count" style="max-width:100px;" min="1" required>
        <button type="button" class="btn btn-danger btn-sm remove-role" style="flex-shrink:0; padding:10px 12px;">✕</button>
      `;
      rolesContainer.appendChild(row);
      row.querySelector('.remove-role').addEventListener('click', () => row.remove());
    });
    // Remove existing
    rolesContainer.querySelectorAll('.remove-role').forEach(btn => {
      btn.addEventListener('click', () => btn.closest('.role-input-row').remove());
    });
  }

  // ─── Smooth Scroll ───────────────────────────────
  document.querySelectorAll('a[href^="#"]').forEach(anchor => {
    anchor.addEventListener('click', e => {
      const target = document.querySelector(anchor.getAttribute('href'));
      if (target) {
        e.preventDefault();
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    });
  });

  // ─── Attendance Checkboxes ───────────────────────
  const markAllBtn = document.getElementById('markAllPresent');
  if (markAllBtn) {
    markAllBtn.addEventListener('click', () => {
      document.querySelectorAll('.attendance-check').forEach(cb => cb.checked = true);
    });
  }

  // ─── Confirm Delete ──────────────────────────────
  document.querySelectorAll('[data-confirm]').forEach(btn => {
    btn.addEventListener('click', e => {
      if (!confirm(btn.dataset.confirm || 'Are you sure?')) e.preventDefault();
    });
  });

  // ─── Table Search/Filter ─────────────────────────
  const tableSearch = document.getElementById('tableSearch');
  if (tableSearch) {
    tableSearch.addEventListener('input', () => {
      const q = tableSearch.value.toLowerCase();
      document.querySelectorAll('[data-searchable] tbody tr').forEach(row => {
        row.style.display = row.textContent.toLowerCase().includes(q) ? '' : 'none';
      });
    });
  }

  // ─── Skill Tag Input ─────────────────────────────
  const skillInput = document.getElementById('skillInput');
  const skillTags = document.getElementById('skillTags');
  const skillHidden = document.getElementById('skills');
  if (skillInput && skillTags && skillHidden) {
    let skills = skillHidden.value ? skillHidden.value.split(',').map(s => s.trim()).filter(Boolean) : [];
    renderSkills();
    skillInput.addEventListener('keydown', e => {
      if ((e.key === 'Enter' || e.key === ',') && skillInput.value.trim()) {
        e.preventDefault();
        const val = skillInput.value.trim().replace(/,/g, '');
        if (val && !skills.includes(val)) { skills.push(val); renderSkills(); }
        skillInput.value = '';
      }
    });
    function renderSkills() {
      skillTags.innerHTML = skills.map(s => `
        <span class="skill-tag">${s} <span style="cursor:pointer;margin-left:4px;" data-skill="${s}">×</span></span>
      `).join('');
      skillHidden.value = skills.join(',');
      skillTags.querySelectorAll('[data-skill]').forEach(x => {
        x.addEventListener('click', () => {
          skills = skills.filter(s => s !== x.dataset.skill);
          renderSkills();
        });
      });
    }
  }

  // ─── Staggered Card Animations ───────────────────
  const observer = new IntersectionObserver(entries => {
    entries.forEach((entry, i) => {
      if (entry.isIntersecting) {
        entry.target.style.animationDelay = `${i * 0.07}s`;
        entry.target.classList.add('page-enter');
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.1 });
  document.querySelectorAll('.card, .stat-card, .activity-card, .feature-card').forEach(el => {
    observer.observe(el);
  });

});
