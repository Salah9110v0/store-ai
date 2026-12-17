/**
 * AI Store Manager - Modern Web UI Application Controller
 * Powered by PyWebView (Chromium WebView2) + Local Python AI Backend
 */

(function () {
  'use strict';

  const { t } = window.I18N;

  // State
  let pyApi = null;
  let activeTab = 'tab-chat';
  let activeSessionId = null;
  let sessions = [];
  let isHistoryOpen = false;
  let charts = {
    trend: null,
    top: null,
    categories: null,
    custom: null
  };
  let currentExplorerData = {
    table: '',
    headers: [],
    rows: [],
    offset: 0,
    limit: 100,
    totalTableRows: 0
  };
  let currentLowStockData = [];
  let currentPoQtyMap = {};
  let currentCurrencySymbol = '';
  let currentBranding = null;
  let activeSessionTitle = '';
  let homeQuestions = [];
  let lastCustomChart = null;
  let pendingLogoSourcePath = '';
  let clearBrandLogoPending = false;
  let pendingToasts = [];
  const SQL_DEFAULT_PORTS = { sqlserver: 1433, postgres: 5432, mysql: 3306 };
  const POS_PRESETS = {
    sqlexpress: {
      engine: 'sqlserver',
      host: 'localhost\\SQLEXPRESS',
      port: 1433,
      db: 'StoreDB',
      guide: 'لبرامج المحاسبة اللي على نفس الجهاز. اترك اسم المستخدم وكلمة المرور فاضيين.'
    },
    lan_pos: {
      engine: 'sqlserver',
      host: '192.168.1.100\\SQLEXPRESS',
      port: 1433,
      db: 'POS_DB',
      guide: 'حط عنوان جهاز المحاسبة بدل 192.168.1.100، وتأكد إنه TCP/IP شغال والمنفذ 1433 مفتوح.'
    },
    postgres: {
      engine: 'postgres',
      host: 'localhost',
      port: 5432,
      db: 'store_db',
      guide: 'المنفذ المعتاد 5432. تأكد من العنوان واسم قاعدة البيانات.'
    },
    mysql: {
      engine: 'mysql',
      host: 'localhost',
      port: 3306,
      db: 'pos_store',
      guide: 'المنفذ المعتاد 3306. تأكد من العنوان واسم قاعدة البيانات.'
    }
  };

  // Wait for pywebviewready
  function initBridge() {
    return new Promise((resolve) => {
      if (window.pywebview && window.pywebview.api) {
        pyApi = window.pywebview.api;
        resolve(pyApi);
      } else {
        window.addEventListener('pywebviewready', () => {
          pyApi = window.pywebview.api;
          resolve(pyApi);
        });
        // Fallback for direct browser preview
        setTimeout(() => {
          if (!pyApi && window.pywebview && window.pywebview.api) {
            pyApi = window.pywebview.api;
          }
          resolve(pyApi);
        }, 1200);
      }
    });
  }

  // DOM Elements
  const elements = {
    // Brand & Dynamic Titles
    brandLogoImg: document.getElementById('brand-logo-img'),
    brandSystemTitle: document.getElementById('brand-system-title'),
    brandSystemSubtitle: document.getElementById('brand-system-subtitle'),

    // KPI elements
    kpiHeaderBar: document.getElementById('kpi-header-bar'),

    // Analyzing Overlay
    aiAnalyzingOverlay: document.getElementById('ai-analyzing-overlay'),
    analyzingTitle: document.getElementById('analyzing-title'),
    analyzingSub: document.getElementById('analyzing-sub'),
    analyzingFill: document.getElementById('analyzing-fill'),
    btnCancelLoading: document.getElementById('btn-cancel-loading'),

    // Quick Suggestions Container
    chatQuickSuggestions: document.getElementById('chat-quick-suggestions'),

    // Nav
    tabButtons: document.querySelectorAll('.seg-btn'),
    viewPanes: document.querySelectorAll('.view-pane'),
    btnHeaderAudit: document.getElementById('btn-header-audit'),
    badgeAuditCount: document.getElementById('badge-audit-count'),
    btnHeaderExecBrief: document.getElementById('btn-header-exec-brief'),
    btnHeaderPrivacy: document.getElementById('btn-header-privacy'),
    btnHeaderSettings: document.getElementById('btn-header-settings'),
    btnHeaderSync: document.getElementById('btn-header-sync'),
    btnExplorerPrev: document.getElementById('btn-explorer-prev'),
    btnExplorerNext: document.getElementById('btn-explorer-next'),
    explorerPageInfo: document.getElementById('explorer-page-info'),
    btnWizardTestConn: document.getElementById('btn-wizard-test-conn'),
    wizardConnStatus: document.getElementById('wizard-conn-status'),
    toastRegion: document.getElementById('toast-region'),
    toastLiveStatus: document.getElementById('toast-live-status'),
    confirmDialog: document.getElementById('app-confirm-dialog'),
    confirmDialogTitle: document.getElementById('confirm-dialog-title'),
    confirmDialogMessage: document.getElementById('confirm-dialog-message'),
    btnConfirmOk: document.getElementById('btn-confirm-ok'),

    // Chat
    labelActiveSession: document.getElementById('label-active-session'),
    btnOpenHistory: document.getElementById('btn-open-history'),
    btnCloseDrawer: document.getElementById('btn-close-drawer'),
    historyDrawer: document.getElementById('history-drawer'),
    historyList: document.getElementById('history-sessions-list'),
    btnClearAllSessions: document.getElementById('btn-clear-all-sessions'),
    btnNewSession: document.getElementById('btn-new-session'),
    chatMessages: document.getElementById('chat-messages-container'),
    chatInput: document.getElementById('chat-user-input'),
    btnSendChat: document.getElementById('btn-send-chat'),

    // Settings Modal & Diagnostics
    modalAiText: document.getElementById('modal-ai-text'),
    modalAiDot: document.getElementById('modal-ai-dot'),
    btnModalTestAi: document.getElementById('btn-modal-test-ai'),
    btnModalClearMemory: document.getElementById('btn-modal-clear-memory'),
    modalSourceName: document.getElementById('modal-source-name'),

    // Setup Wizard Modal
    wizardModal: document.getElementById('setup-wizard-modal'),
    wizardWelcomeBanner: document.getElementById('wizard-welcome-banner'),
    btnCloseWizard: document.getElementById('btn-close-wizard'),
    btnSaveWizard: document.getElementById('btn-save-wizard'),
    btnLoadDemo: document.getElementById('btn-load-demo'),
    wizardSrcBtns: document.querySelectorAll('.wizard-src-btn'),
    wizardFilePath: document.getElementById('wizard-file-path'),
    btnWizardBrowse: document.getElementById('btn-wizard-browse'),
    syncState: document.getElementById('sync-state'),
    importReport: document.getElementById('import-report'),
    importReportBody: document.getElementById('import-report-body'),
    btnSaveColumns: document.getElementById('btn-save-columns'),

    // Charts & AI Chart Studio
    btnRefreshCharts: document.getElementById('btn-refresh-charts'),
    btnExportTrendChart: document.getElementById('btn-export-trend-chart'),
    btnExportTopChart: document.getElementById('btn-export-top-chart'),
    btnExportCategoriesChart: document.getElementById('btn-export-categories-chart'),
    btnExportAiChart: document.getElementById('btn-export-ai-chart'),
    canvasTrend: document.getElementById('chart-sales-trend'),
    canvasTop: document.getElementById('chart-top-products'),
    canvasCategories: document.getElementById('chart-categories'),
    inputChartPrompt: document.getElementById('input-chart-prompt'),
    btnGenerateCustomChart: document.getElementById('btn-generate-custom-chart'),
    chartSuggestionsContainer: document.getElementById('chart-dynamic-suggestions-pills'),
    aiCustomChartContainer: document.getElementById('ai-custom-chart-container'),
    aiCustomChartTitle: document.getElementById('ai-custom-chart-title'),
    aiCustomChartSummary: document.getElementById('ai-custom-chart-summary'),
    canvasCustomChart: document.getElementById('chart-ai-custom'),

    // Low Stock & Reorder PO
    lowStockSearch: document.getElementById('low-stock-search'),
    tbodyLowStock: document.getElementById('tbody-low-stock'),
    btnExportLowStock: document.getElementById('btn-export-low-stock'),
    poCoverageDays: document.getElementById('po-coverage-days'),
    poSummaryPill: document.getElementById('po-summary-pill'),
    btnExportPoExcel: document.getElementById('btn-export-po-excel'),
    btnExportPoPdf: document.getElementById('btn-export-po-pdf'),

    // Commercial Dialogs & Settings Extensions
    auditRadarDialog: document.getElementById('audit-radar-dialog'),
    auditSummaryPills: document.getElementById('audit-summary-pills'),
    tbodyAuditAlerts: document.getElementById('tbody-audit-alerts'),
    btnRefreshAudit: document.getElementById('btn-refresh-audit'),
    btnCloseAudit: document.getElementById('btn-close-audit'),
    privacyPinDialog: document.getElementById('privacy-pin-dialog'),
    privacyPinForm: document.getElementById('privacy-pin-form'),
    privacyStatusDesc: document.getElementById('privacy-status-desc'),
    privacyUnlockGroup: document.getElementById('privacy-unlock-group'),
    privacySetupGroup: document.getElementById('privacy-setup-group'),
    inputPinUnlock: document.getElementById('input-pin-unlock'),
    inputPinNew: document.getElementById('input-pin-new'),
    btnPinLockNow: document.getElementById('btn-pin-lock-now'),
    btnPinDisable: document.getElementById('btn-pin-disable'),
    btnPrivacyCancel: document.getElementById('btn-privacy-cancel'),
    brandCompanyInput: document.getElementById('brand-company-input'),
    brandSubtitleInput: document.getElementById('brand-subtitle-input'),
    brandWatermarkInput: document.getElementById('brand-watermark-input'),
    btnPickBrandLogo: document.getElementById('btn-pick-brand-logo'),
    brandLogoFilename: document.getElementById('brand-logo-filename'),
    btnSaveBranding: document.getElementById('btn-save-branding'),
    btnResetBranding: document.getElementById('btn-reset-branding'),
    licenseStatusBadge: document.getElementById('license-status-badge'),
    licenseHwidCode: document.getElementById('license-hwid-code'),
    btnCopyHwid: document.getElementById('btn-copy-hwid'),
    licenseCustomerInput: document.getElementById('license-customer-input'),
    licenseKeyInput: document.getElementById('license-key-input'),
    btnActivateLicense: document.getElementById('btn-activate-license'),

    // Table Explorer
    selectExplorerTable: document.getElementById('select-explorer-table'),
    badgeTableRows: document.getElementById('badge-table-rows-count'),
    theadExplorer: document.getElementById('thead-explorer'),
    tbodyExplorer: document.getElementById('tbody-explorer'),
    btnExportExplorerTable: document.getElementById('btn-export-explorer-table')
  };

  // ==========================================
  // Initialization
  // ==========================================
  async function initApp() {
    await initBridge();
    try {
      await restorePreferences();
    } catch (e) {
      console.warn('Preferences not restored:', e);
    }
    setupEventListeners();
    setupPreferences();
    initShortcutsManager();
    document.body.classList.remove('booting');

    // Check if valid data source exists, otherwise open first-run setup wizard
    try {
      if (pyApi && pyApi.get_active_source) {
        const src = await pyApi.get_active_source();
        if (!src || !src.has_valid_source) {
          openSetupWizard(true);
        }
      }
    } catch (e) {
      console.warn('First-run check failed:', e);
    }

    await waitForFirstRead();
    await refreshAllData();
    watchDataChanges();
  }

  // ملف كبير بينقرأ لأول مرة: النافذة بتفتح فوراً، وبنعرض وين وصلت القراءة
  async function waitForFirstRead() {
    if (!pyApi || typeof pyApi.get_load_progress !== 'function') return;
    let progress = await pyApi.get_load_progress();
    if (!progress || !progress.active) return;
    showAnalyzingOverlay(t('بقرأ بياناتك...'));
    while (progress && progress.active) {
      await new Promise((done) => setTimeout(done, 1000));
      progress = await pyApi.get_load_progress();
    }
    hideAnalyzingOverlay();
  }

  // البيانات تتغير مع كل بيعة: نسأل كل 10 ثواني، وإذا في جديد نحدّث الأرقام والصفحة المفتوحة بدون ما نقاطع المستخدم
  let shownDataVersion = null;
  async function watchDataChanges() {
    if (!pyApi || typeof pyApi.get_data_state !== 'function') return;
    try {
      const state = await pyApi.get_data_state();
      if (state) {
        if (shownDataVersion !== null && state.version !== shownDataVersion) {
          await loadKpis();
          if (activeTab === 'tab-charts') await loadChartsData();
          if (activeTab === 'tab-low-stock') await loadLowStockData();
        }
        shownDataVersion = state.version;
        renderSyncState(state);
      }
    } catch (e) {
      console.warn('Data watch failed:', e);
    }
    setTimeout(watchDataChanges, 10000);
  }

  function renderSyncState(state) {
    if (!elements.syncState) return;
    const locale = I18N.lang === 'en' ? 'en-GB' : 'ar-JO-u-nu-latn';
    const time = state.synced_at ? new Date(state.synced_at * 1000).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', hour12: true }) : '';
    elements.syncState.classList.toggle('sync-error', Boolean(state.error));
    elements.syncState.textContent = state.syncing ? t('بقرأ البيانات الجديدة...') : time ? t('آخر تحديث {time}', { time }) : t('تحديث البيانات');
    elements.btnHeaderSync.title = state.error || t('تحديث البيانات الآن');
  }

  async function refreshAllData() {
    if (!pyApi) return;
    try {
      await loadKpis();
      await loadSourceInfo();
      await loadAiStatus();
      await loadSessions(true);
      await loadExplorerTables();
      await loadChartSuggestions();
      await loadCommercialState();
    } catch (e) {
      console.warn('Error refreshing data:', e);
    }
  }

  // ==========================================
  // Event Listeners
  // ==========================================
  function setupEventListeners() {
    // Navigation Tabs
    elements.tabButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        const targetTab = btn.getAttribute('data-tab');
        switchTab(targetTab);
      });
    });

    // Header Quick Action Icons (macOS Modern Style)
    if (elements.btnHeaderAudit) {
      elements.btnHeaderAudit.addEventListener('click', openAuditDialog);
    }
    if (elements.btnHeaderExecBrief) {
      elements.btnHeaderExecBrief.addEventListener('click', handleExportExecutiveBrief);
    }
    if (elements.btnHeaderPrivacy) {
      elements.btnHeaderPrivacy.addEventListener('click', openPrivacyDialog);
    }
    if (elements.btnHeaderSettings) {
      elements.btnHeaderSettings.addEventListener('click', (e) => {
        e.preventDefault();
        openSetupWizard(false);
      });
    }
    if (elements.btnHeaderSync) {
      elements.btnHeaderSync.addEventListener('click', async () => {
        elements.btnHeaderSync.classList.add('loading');
        showAnalyzingOverlay(t('بقرأ بياناتك من جديد...'));
        try {
          if (pyApi && pyApi.reanalyze_database) {
            await pyApi.reanalyze_database();
          }
          await refreshAllData();
        } catch (e) {
          console.error('Sync error:', e);
        } finally {
          elements.btnHeaderSync.classList.remove('loading');
          hideAnalyzingOverlay();
        }
      });
    }

    // Chat Drawer Toggle
    elements.btnOpenHistory.addEventListener('click', toggleHistoryDrawer);
    elements.btnCloseDrawer.addEventListener('click', toggleHistoryDrawer);

    // New Session & Clear
    elements.btnNewSession.addEventListener('click', createNewSession);
    elements.btnClearAllSessions.addEventListener('click', clearAllSessions);

    elements.btnCancelLoading.addEventListener('click', () => {
      elements.btnCancelLoading.classList.add('hidden');
      pyApi.cancel_loading();
    });

    // Modal AI Diagnostics & Memory Actions
    if (elements.btnModalTestAi) {
      elements.btnModalTestAi.addEventListener('click', async () => {
        if (!pyApi) return;
        elements.btnModalTestAi.disabled = true;
        try {
          const res = await pyApi.test_ai_connection();
          if (res && res.success) {
            showAiStatus(res);
            showToast(res.message, 'success');
          } else {
            showToast(res?.error || t('ما قدرت أفحص الذكاء الاصطناعي.'), 'warning');
          }
        } catch (err) {
          showToast(t('صار خطأ: {error}', { error: err }), 'error');
        } finally {
          elements.btnModalTestAi.disabled = false;
        }
      });
    }

    if (elements.btnModalClearMemory) {
      elements.btnModalClearMemory.addEventListener('click', async () => {
        closeSetupWizard();
        await createNewSession();
      });
    }

    // Chat Input
    elements.btnSendChat.addEventListener('click', handleSendMessage);
    elements.chatInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        handleSendMessage();
      }
    });

    // Charts Refresh & Export
    if (elements.btnRefreshCharts) elements.btnRefreshCharts.addEventListener('click', loadChartsData);
    if (elements.btnExportTrendChart) {
      elements.btnExportTrendChart.addEventListener('click', async () => {
        await exportChartToImage(elements.canvasTrend, document.getElementById('title-chart-trend').textContent);
      });
    }
    if (elements.btnExportTopChart) {
      elements.btnExportTopChart.addEventListener('click', async () => {
        await exportChartToImage(elements.canvasTop, document.getElementById('title-chart-top').textContent);
      });
    }
    if (elements.btnExportCategoriesChart) {
      elements.btnExportCategoriesChart.addEventListener('click', async () => {
        await exportChartToImage(elements.canvasCategories, document.getElementById('title-chart-categories').textContent);
      });
    }
    if (elements.btnExportAiChart) {
      elements.btnExportAiChart.addEventListener('click', async () => {
        const title = elements.aiCustomChartTitle.textContent.trim();
        await exportChartToImage(elements.canvasCustomChart, title);
      });
    }

    // AI Chart Studio
    if (elements.btnGenerateCustomChart) {
      elements.btnGenerateCustomChart.addEventListener('click', () => handleGenerateCustomChart());
    }
    if (elements.inputChartPrompt) {
      elements.inputChartPrompt.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') handleGenerateCustomChart();
      });
    }

    // Low Stock Search
    elements.lowStockSearch.addEventListener('input', (e) => {
      filterLowStock(e.target.value.trim().toLowerCase());
    });

    // Low Stock Export & PO Reorder
    elements.btnExportLowStock.addEventListener('click', exportLowStockToExcel);
    if (elements.poCoverageDays) {
      elements.poCoverageDays.addEventListener('change', loadLowStockData);
    }
    if (elements.btnExportPoExcel) {
      elements.btnExportPoExcel.addEventListener('click', () => handleExportPo('excel'));
    }
    if (elements.btnExportPoPdf) {
      elements.btnExportPoPdf.addEventListener('click', () => handleExportPo('pdf'));
    }

    // Commercial Dialogs, POS Presets, White-Label Branding & License
    setupCommercialEventListeners();

    // Table Explorer select & pagination
    elements.selectExplorerTable.addEventListener('change', (e) => {
      loadTableData(e.target.value, 0);
    });
    if (elements.btnExplorerPrev) {
      elements.btnExplorerPrev.addEventListener('click', () => {
        const prevOffset = Math.max(0, currentExplorerData.offset - currentExplorerData.limit);
        if (currentExplorerData.table && prevOffset !== currentExplorerData.offset) {
          loadTableData(currentExplorerData.table, prevOffset);
        }
      });
    }
    if (elements.btnExplorerNext) {
      elements.btnExplorerNext.addEventListener('click', () => {
        const nextOffset = currentExplorerData.offset + currentExplorerData.limit;
        if (currentExplorerData.table && nextOffset < currentExplorerData.totalTableRows) {
          loadTableData(currentExplorerData.table, nextOffset);
        }
      });
    }

    // Table Explorer Export
    elements.btnExportExplorerTable.addEventListener('click', exportExplorerTableToExcel);

    // Setup Wizard Modal & Server Type Port Switch
    const sqlTypeSelect = document.getElementById('wizard-sql-type');
    const sqlPortInput = document.getElementById('wizard-sql-port');
    if (sqlTypeSelect && sqlPortInput) {
      sqlTypeSelect.addEventListener('change', () => {
        sqlPortInput.value = SQL_DEFAULT_PORTS[sqlTypeSelect.value] || 1433;
      });
    }
    if (elements.btnWizardTestConn) {
      elements.btnWizardTestConn.addEventListener('click', handleTestWizardConnection);
    }
    if (elements.btnCloseWizard) elements.btnCloseWizard.addEventListener('click', closeSetupWizard);
    if (elements.btnSaveWizard) elements.btnSaveWizard.addEventListener('click', saveSetupWizard);
    if (elements.btnSaveColumns) elements.btnSaveColumns.addEventListener('click', saveColumnRoles);
    if (elements.btnLoadDemo) elements.btnLoadDemo.addEventListener('click', handleLoadDemoData);

    if (elements.wizardModal) {
      elements.wizardModal.addEventListener('click', (e) => {
        if (e.target === elements.wizardModal && !isWizardFirstRun) {
          closeSetupWizard();
        }
      });
    }

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && elements.wizardModal && elements.wizardModal.classList.contains('open') && !isWizardFirstRun) {
        closeSetupWizard();
      }
    });

    elements.wizardSrcBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        elements.wizardSrcBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const stype = btn.getAttribute('data-src-type');
        const grpFile = document.getElementById('wizard-group-file');
        const grpSql = document.getElementById('wizard-group-sqlserver');
        if (stype === 'sqlserver') {
          if (grpFile) grpFile.style.display = 'none';
          if (grpSql) grpSql.style.display = 'flex';
        } else {
          if (grpFile) grpFile.style.display = 'flex';
          if (grpSql) grpSql.style.display = 'none';
          elements.wizardFilePath.placeholder = { excel: 'C:\\store_data.xlsx', sqlite: 'C:\\store_data.db', csv: 'C:\\store_data.csv' }[stype];
        }
      });
    });

    elements.btnWizardBrowse.addEventListener('click', handleBrowseFile);
    document.getElementById('btn-save-template')?.addEventListener('click', saveStoreTemplate);
  }

  // ==========================================
  // Navigation & Tabs
  // ==========================================
  function switchTab(tabId) {
    activeTab = tabId;
    elements.tabButtons.forEach(btn => {
      const on = btn.getAttribute('data-tab') === tabId;
      btn.classList.toggle('active', on);
      if (on) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    elements.viewPanes.forEach(pane => pane.classList.toggle('active', pane.id === tabId));

    if (tabId === 'tab-charts') {
      loadChartsData();
    } else if (tabId === 'tab-low-stock') {
      loadLowStockData();
    } else if (tabId === 'tab-explorer') {
      if (elements.selectExplorerTable.value) {
        loadTableData(elements.selectExplorerTable.value, currentExplorerData.offset || 0);
      }
    }
  }

  function showToast(text, type = 'info', durationMs = 5000) {
    const message = plain(text);
    const dlgOpen = document.querySelector('dialog[open]');
    if (dlgOpen) {
      pendingToasts.push({ message, type, durationMs });
      return;
    }
    const region = elements.toastRegion;
    if (!region) return;

    if (elements.toastLiveStatus) {
      elements.toastLiveStatus.textContent = '';
      requestAnimationFrame(() => {
        if (elements.toastLiveStatus) elements.toastLiveStatus.textContent = message;
      });
    }

    const item = document.createElement('div');
    item.className = `toast-item toast-${type}`;

    const msgSpan = document.createElement('span');
    msgSpan.className = 'toast-msg';
    msgSpan.textContent = message;

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'btn-toast-close';
    closeBtn.setAttribute('aria-label', t('إغلاق'));
    closeBtn.textContent = '×';

    item.innerHTML = icon({ success: 'icon-check', error: 'icon-alert', warning: 'icon-alert' }[type] || 'icon-info');
    item.appendChild(msgSpan);
    item.appendChild(closeBtn);
    region.appendChild(item);

    try {
      if (!region.matches(':popover-open')) {
        region.showPopover();
      }
    } catch (_) {}

    let timer = null;
    const removeToast = () => {
      if (timer) clearTimeout(timer);
      if (item.parentNode === region) {
        region.removeChild(item);
      }
      if (!region.querySelector('.toast-item')) {
        try {
          if (region.matches(':popover-open')) region.hidePopover();
        } catch (_) {}
      }
    };

    const startTimer = () => {
      if (durationMs > 0) {
        timer = setTimeout(removeToast, type === 'error' ? Math.max(durationMs, 7000) : durationMs);
      }
    };

    closeBtn.addEventListener('click', removeToast);
    item.addEventListener('mouseenter', () => { if (timer) clearTimeout(timer); });
    item.addEventListener('mouseleave', startTimer);
    item.addEventListener('focusin', () => { if (timer) clearTimeout(timer); });
    item.addEventListener('focusout', startTimer);
    startTimer();
  }

  function showConfirmModal(title, message, confirmLabel = t('تأكيد'), isDanger = false) {
    const dlg = elements.confirmDialog;
    if (!dlg || typeof dlg.showModal !== 'function') {
      return Promise.resolve(false);
    }
    const opener = document.activeElement;
    if (elements.confirmDialogTitle) elements.confirmDialogTitle.textContent = title || '';
    if (elements.confirmDialogMessage) elements.confirmDialogMessage.textContent = message || '';
    if (elements.btnConfirmOk) {
      elements.btnConfirmOk.textContent = confirmLabel;
      elements.btnConfirmOk.className = isDanger ? 'btn btn-primary btn-danger' : 'btn btn-primary';
    }
    dlg.returnValue = '';

    // Light-dismiss fallback when browser lacks closedby="any"
    let pointerDownInside = false;
    const onPointerDown = (e) => {
      const rect = dlg.getBoundingClientRect();
      pointerDownInside = e.clientX >= rect.left && e.clientX <= rect.right && e.clientY >= rect.top && e.clientY <= rect.bottom;
    };
    const onPointerUp = (e) => {
      if (!pointerDownInside && e.target === dlg) {
        dlg.close('cancel');
      }
    };
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      dlg.addEventListener('pointerdown', onPointerDown);
      dlg.addEventListener('pointerup', onPointerUp);
    }

    return new Promise((resolve) => {
      dlg.addEventListener('close', () => {
        dlg.removeEventListener('pointerdown', onPointerDown);
        dlg.removeEventListener('pointerup', onPointerUp);
        const confirmed = dlg.returnValue === 'confirm';
        if (opener && typeof opener.focus === 'function') {
          opener.focus();
        }
        const queued = pendingToasts.splice(0);
        queued.forEach(t => showToast(t.message, t.type, t.durationMs));
        resolve(confirmed);
      }, { once: true });
      dlg.showModal();
    });
  }

  function toggleHistoryDrawer() {
    isHistoryOpen = !isHistoryOpen;
    if (isHistoryOpen) {
      elements.historyDrawer.classList.add('open');
      loadSessions(false);
    } else {
      elements.historyDrawer.classList.remove('open');
    }
  }

  // ==========================================
  // Dynamic UI & KPIs & Profiling
  // ==========================================
  function showAnalyzingOverlay(title, sub) {
    if (!elements.aiAnalyzingOverlay) return;
    if (elements.analyzingTitle) elements.analyzingTitle.textContent = title || '';
    if (elements.analyzingSub) elements.analyzingSub.textContent = sub || '';
    elements.aiAnalyzingOverlay.classList.remove('hidden');
    clearInterval(loadingTimer);
    if (pyApi && typeof pyApi.get_load_progress === 'function') loadingTimer = setInterval(() => showLoadProgress(sub || ''), 1000);
  }

  let loadingTimer = null;
  async function showLoadProgress(sub) {
    const progress = await pyApi.get_load_progress().catch(() => null);
    if (elements.aiAnalyzingOverlay.classList.contains('hidden')) return;
    const active = Boolean(progress && progress.active);
    elements.analyzingFill.classList.toggle('measured', active);
    elements.analyzingFill.style.width = active ? `${Math.max(progress.done, 1)}%` : '';
    elements.btnCancelLoading.classList.toggle('hidden', !active);
    if (!active) {
      elements.analyzingSub.textContent = sub;
      return;
    }
    const minutes = progress.seconds_left === null ? null : Math.ceil(progress.seconds_left / 60);
    const left = minutes === null ? '' : minutes <= 1 ? t('باقي أقل من دقيقة.') : minutes === 2 ? t('باقي حوالي دقيقتين.') : t('باقي حوالي {n} دقائق.', { n: minutes });
    elements.analyzingSub.textContent = `${t('ملف كبير: انقرأ {done}% ({rows} سطر).', { done: progress.done, rows: progress.rows.toLocaleString('en-US') })} ${left}`;
  }

  function hideAnalyzingOverlay() {
    if (!elements.aiAnalyzingOverlay) return;
    elements.aiAnalyzingOverlay.classList.add('hidden');
    clearInterval(loadingTimer);
    elements.analyzingFill.classList.remove('measured');
    elements.analyzingFill.style.width = '';
    elements.btnCancelLoading.classList.add('hidden');
  }

  function renderQuickSuggestions(questions) {
    if (!elements.chatQuickSuggestions || !questions || !questions.length) return;
    elements.chatQuickSuggestions.innerHTML = '';
    questions.forEach((q) => {
      const btn = document.createElement('button');
      btn.className = 'quick-pill';
      btn.dataset.prompt = q;
      btn.type = 'button';
      btn.dir = 'auto';
      btn.textContent = q;
      btn.addEventListener('click', () => {
        if (elements.chatInput) {
          elements.chatInput.value = q;
          switchTab('tab-chat');
          handleSendMessage();
        }
      });
      elements.chatQuickSuggestions.appendChild(btn);
    });
  }

  function renderKpiCards(kpis) {
    // شريط المجاميع: الرقم كبير ووحدته صغيرة جنبه
    const cards = kpis.cards && kpis.cards.length ? kpis.cards : [
      { title: t('المبيعات'), formatted_value: kpis.total_revenue },
      { title: t('الفواتير'), formatted_value: kpis.total_invoices },
      { title: t('المخزون'), formatted_value: kpis.total_stock },
      { title: t('النواقص'), formatted_value: kpis.low_stock_count }
    ];
    elements.kpiHeaderBar.innerHTML = cards.map(card => {
      const [, number, unit] = /^([-+\d.,•]+)\s*(.*)$/.exec(card.formatted_value || '0') || [null, card.formatted_value, ''];
      return `
        <div class="kpi-card">
          <span class="kpi-title" title="${escapeHtml(card.title)}">${escapeHtml(card.title)}</span>
          <span class="kpi-value" title="${escapeHtml(card.formatted_value)}">${escapeHtml(number)}${unit ? ` <small>${escapeHtml(unit)}</small>` : ''}</span>
        </div>`;
    }).join('');
  }

  // عمود كله أرقام بينصف على جهة الأرقام
  function numericColumns(headers, rows) {
    const number = /^[-+‎]*[\d,]+(\.\d+)?\s*(%|[^\d\s-]\S{0,5})?$/;
    return headers.map((_, i) => {
      const values = rows.map(r => String(r[i] ?? '').trim()).filter(Boolean);
      return values.length > 0 && values.every(v => v === '-' || v === '••••' || number.test(v));
    });
  }

  function tableHtml(headers, rows) {
    const num = numericColumns(headers, rows).map(n => (n ? ' class="num"' : ''));
    return `<thead><tr>${headers.map((h, i) => `<th${num[i]}>${escapeHtml(h)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(row => `<tr>${row.map((v, i) => `<td${num[i]}><bdi>${escapeHtml(v)}</bdi></td>`).join('')}</tr>`).join('')}</tbody>`;
  }

  function reportLanguage(report) {
    if (report.language) return report.language;
    return /[؀-ۿ]/.test(`${report.title || ''}${report.deep_analysis || ''}`) ? 'ar' : I18N.lang;
  }

  async function loadKpis() {
    if (!pyApi) return;
    try {
      const kpis = await pyApi.get_kpis();
      if (typeof kpis.currency_symbol === 'string') currentCurrencySymbol = kpis.currency_symbol;
      if (kpis.branding) applyBrandingState(kpis.branding);
      // شاشة النواقص وأوامر الشراء للمحلات فقط
      const stockTab = document.querySelector('[data-tab="tab-low-stock"]');
      if (stockTab) stockTab.classList.toggle('hidden', kpis.is_shop === false);
      if (kpis.is_shop === false && activeTab === 'tab-low-stock') switchTab('tab-chat');
      if (kpis.period_comparison) renderPeriodComparison(kpis.period_comparison, kpis.currency_symbol || '');
      if (kpis.privacy) applyPrivacyHeaderBadge(kpis.privacy);

      // اسم الشركة إذا انكتب بالإعدادات، وإلا الاسم المأخوذ من البيانات
      const brand = kpis.branding || {};
      elements.brandSystemTitle.textContent = (brand.company_name ? brand.effective_title : kpis.system_title) || t('لوحة إدارة المتجر');
      elements.brandSystemSubtitle.textContent = brand.subtitle || 'Store AI';

      if (kpis.suggested_questions && kpis.suggested_questions.length) {
        homeQuestions = kpis.suggested_questions;
        if (isChatEmpty()) renderQuickSuggestions(homeQuestions);
        if (kpis.is_shop === false) {  // المثال من أسئلة هاي البيانات، مش عن المبيعات
          elements.chatInput.placeholder = t('اكتب سؤالك، مثل: {question}', { question: homeQuestions[0] });
          document.getElementById('input-chart-prompt').placeholder = t('مثل: {question}', { question: homeQuestions[1] || homeQuestions[0] });
        } else {
          elements.chatInput.placeholder = t('اكتب سؤالك، مثل: كم مبيعات آخر 7 أيام؟');
          document.getElementById('input-chart-prompt').placeholder = t('مثل: قارن مبيعات الفروع، أو المبيعات حسب الشهر');
        }
      }
      renderKpiCards(kpis);
    } catch (e) {
      console.error('Error loading KPIs:', e);
    }
  }

  async function loadSourceInfo() {
    if (!pyApi) return;
    try {
      const src = await pyApi.get_active_source();
      const labelText = `${src.type_label}: ${src.display_name}`;
      if (elements.modalSourceName) elements.modalSourceName.textContent = labelText;
      if (elements.wizardFilePath) elements.wizardFilePath.value = src.file_path || '';

      // مزامنة زر نوع المصدر وبيانات السيرفر المحفوظة داخل نافذة الإعدادات
      if (src.source_type && elements.wizardSrcBtns) {
        const isServerSrc = ['sqlserver', 'postgres', 'mysql'].includes(src.source_type);
        const targetBtnType = isServerSrc ? 'sqlserver' : src.source_type;
        elements.wizardSrcBtns.forEach(b => {
          if (b.getAttribute('data-src-type') === targetBtnType) {
            b.classList.add('active');
          } else {
            b.classList.remove('active');
          }
        });
        const grpFile = document.getElementById('wizard-group-file');
        const grpSql = document.getElementById('wizard-group-sqlserver');
        if (isServerSrc) {
          if (grpFile) grpFile.style.display = 'none';
          if (grpSql) grpSql.style.display = 'flex';
        } else {
          if (grpFile) grpFile.style.display = 'flex';
          if (grpSql) grpSql.style.display = 'none';
        }
        if (src.cloud_config) {
          const elType = document.getElementById('wizard-sql-type');
          const elHost = document.getElementById('wizard-sql-host');
          const elPort = document.getElementById('wizard-sql-port');
          const elDb = document.getElementById('wizard-sql-db');
          const elUser = document.getElementById('wizard-sql-user');
          const elPass = document.getElementById('wizard-sql-pass');
          if (elType && src.cloud_config.db_type) elType.value = src.cloud_config.db_type;
          if (elHost && src.cloud_config.host) elHost.value = src.cloud_config.host;
          if (elPort && src.cloud_config.port) elPort.value = src.cloud_config.port;
          if (elDb && src.cloud_config.database !== undefined) elDb.value = src.cloud_config.database || '';
          if (elUser && src.cloud_config.username !== undefined) elUser.value = src.cloud_config.username || '';
          if (elPass) elPass.value = '';
        }
      }
    } catch (e) {
      console.error('Error loading source info:', e);
    }
  }

  async function loadAiStatus() {
    if (!pyApi) return;
    try {
      showAiStatus(await pyApi.get_ai_status());
    } catch (e) {
      console.error('Error loading AI status:', e);
    }
  }

  function showAiStatus(status) {
    if (elements.modalAiText) elements.modalAiText.textContent = plain(status.text);
    if (elements.modalAiDot && status.color) elements.modalAiDot.style.background = status.color;
  }

  // ==========================================
  // Chat & Reports
  // ==========================================
  async function handleSendMessage() {
    const prompt = elements.chatInput.value.trim();
    if (!prompt || !pyApi) return;

    elements.chatInput.value = '';
    elements.btnSendChat.disabled = true;

    // Append user message to DOM
    appendUserBubble(prompt);

    // Append loading placeholder
    const loadingId = 'ai-loading-' + Date.now();
    appendLoadingBubble(loadingId);

    try {
      const report = await pyApi.ask_ai(prompt, activeSessionId);
      removeElementById(loadingId);
      appendAiReportCard(report);
      loadKpis(); // update counters if any state changed
      loadSessions(false);
    } catch (e) {
      removeElementById(loadingId);
      appendErrorBubble(t('صار خطأ: {error}', { error: e }));
    } finally {
      elements.btnSendChat.disabled = false;
      elements.chatInput.focus();
    }
  }

  function appendUserBubble(text) {
    elements.chatMessages.querySelector('.empty-chat')?.remove();
    setChatEmpty(false);
    const div = document.createElement('div');
    div.className = 'chat-msg-user';
    div.innerHTML = `<span dir="auto">${escapeHtml(text)}</span>`;
    elements.chatMessages.appendChild(div);
    scrollToBottom();
  }

  function appendLoadingBubble(id) {
    const div = document.createElement('div');
    div.id = id;
    div.className = 'chat-msg-ai chat-loading';
    div.setAttribute('role', 'status');
    div.textContent = t('بحسب الجواب من بياناتك...');
    elements.chatMessages.appendChild(div);
    scrollToBottom();
  }

  function appendErrorBubble(errText) {
    const div = document.createElement('div');
    div.className = 'chat-msg-ai chat-error';
    div.innerHTML = `${icon('icon-alert')}<span>${escapeHtml(errText)}</span>`;
    elements.chatMessages.appendChild(div);
    scrollToBottom();
  }

  function appendAiReportCard(report) {
    const lang = reportLanguage(report);
    const say = (text) => escapeHtml(plain(text));
    const facts = (items) => (items && items.length
      ? `<dl class="facts">${items.map(m => `<div><dt>${say(m.label)}</dt><dd><bdi>${say(m.value)}</bdi></dd></div>`).join('')}</dl>` : '');
    const text = (value) => (value ? `<p class="answer-text">${say(value)}</p>` : '');
    const div = document.createElement('article');
    div.className = 'chat-msg-ai';
    div.lang = lang;
    div.dir = lang === 'en' ? 'ltr' : 'rtl';

    let html = `
      <div class="report-header">
        <div class="report-title-box">
          <h2 class="report-title">${say(String(report.title || t('الجواب')).replaceAll(' | ', lang === 'en' ? ', ' : '، '))}</h2>
          <span class="report-source">${say(report.source_label || t('من بياناتك'))}</span>
        </div>
        <button type="button" class="btn btn-quiet btn-export-pdf" title="${escapeHtml(t('حفظ الجواب PDF'))}">${icon('icon-brief')}PDF</button>
      </div>`;

    if (report.format_type === 'direct_kpi' && report.direct_kpi) {
      const dk = report.direct_kpi;
      const value = plain(dk.main_value);
      html += `
        <div class="direct-kpi-val${value.length > 22 ? ' long' : ''}"><bdi>${escapeHtml(value)}</bdi></div>
        <div class="direct-kpi-lbl">${say(dk.main_label)}</div>
        ${text(dk.summary)}${facts(dk.meta_items)}`;

    } else if (report.format_type === 'comparison' && report.comparison_info) {
      const ci = report.comparison_info;
      html += `<div class="comparison-grid">${ci.entities.map(e => `
          <div class="comparison-tile">
            <div class="comparison-name">${say(e.name)}</div>
            <div class="comparison-val"><bdi>${say(e.value)}</bdi></div>
            <div class="comparison-lbl">${say(e.metric_label)}</div>
            ${(e.details || []).map(d => `<div class="comparison-details">${say(d.label)}: <strong>${say(d.value)}</strong></div>`).join('')}
          </div>`).join('')}</div>${text(ci.verdict)}`;

    } else if (report.format_type === 'advisory' && report.advisory_info) {
      const adv = report.advisory_info;
      const icons = { action: 'icon-check', tip: 'icon-bulb', warning: 'icon-alert' };
      html += `${text(adv.summary)}
        <ul class="advisory-actions-list">${adv.actions.map(act => `
          <li class="advisory-action-item ${escapeHtml(act.type || 'action')}">${icon(icons[act.type] || 'icon-check')}
            <div>
              <div class="advisory-item-title">${say(act.title)}</div>
              <div class="advisory-item-text">${say(act.text)}</div>
            </div>
          </li>`).join('')}</ul>`;

    } else {
      if (report.metrics && report.metrics.length > 0) {
        html += `<div class="report-kpi-grid">${report.metrics.map(m => `
          <div><div class="rep-kpi-lbl">${say(m.label)}</div><div class="rep-kpi-val"><bdi>${say(m.value)}</bdi></div></div>`).join('')}</div>`;
      }
      html += text(report.deep_analysis);
      if (report.recommendations && report.recommendations.length > 0) {
        html += `<ul class="rec-list">${report.recommendations.map(r => `<li>${say(r)}</li>`).join('')}</ul>`;
      }
    }

    const headers = report.table_headers || [];
    const rows = report.table_rows || [];
    if (report.format_type !== 'direct_kpi' && headers.length > 0 && rows.length > 0) {
      html += `
        <div class="report-table-section">
          <div class="table-toolbar">
            <span>${escapeHtml(t('عدد السطور: {n}', { n: rows.length }))}</span>
            <button type="button" class="btn btn-quiet btn-export-excel">${icon('icon-excel')}Excel</button>
          </div>
          <div class="table-responsive-box" role="region" aria-label="${escapeHtml(t('جدول الجواب'))}" tabindex="0">
            <table class="modern-table">${tableHtml(headers, rows)}</table>
          </div>
        </div>`;
    }

    if (report.sql_query || report.sql) {
      html += `
        <details class="sql-accordion">
          <summary>${escapeHtml(t('كيف انحسب الجواب (SQL)'))}</summary>
          <div class="sql-code-box">${escapeHtml(report.sql_query || report.sql)}</div>
        </details>`;
    }
    div.innerHTML = html;

    div.querySelector('.btn-export-excel')?.addEventListener('click', () => {
      exportReportToExcel(plain(report.title) || t('تقرير'), headers, rows);
    });
    div.querySelector('.btn-export-pdf').addEventListener('click', () => {
      const summary = report.deep_analysis
        || report.direct_kpi?.summary
        || [report.advisory_info?.summary, ...(report.advisory_info?.actions || []).map(a => `${a.title}\n${a.text}`)].filter(Boolean).join('\n\n')
        || report.comparison_info?.verdict
        || '';
      let pdfHeaders = headers;
      let pdfRows = rows;
      if ((!headers.length || !rows.length) && report.direct_kpi) {
        const dk = report.direct_kpi;
        pdfHeaders = lang === 'en' ? ['Figure', 'Value'] : ['المؤشر', 'القيمة'];
        pdfRows = [[dk.main_label || '', dk.main_value || ''], ...(dk.meta_items || []).map(m => [m.label, m.value])];
      }
      exportReportToPdf(plain(report.title) || t('تقرير'), pdfHeaders, pdfRows, plain(summary), lang);
    });

    elements.chatMessages.appendChild(div);
    scrollToBottom();
    renderQuickSuggestions(report.suggested_questions);
  }

  function scrollToBottom() {
    // الجواب الطويل بيبلّش من أوله، مش من آخره
    const last = elements.chatMessages.lastElementChild;
    if (last) elements.chatMessages.scrollTop = Math.max(0, last.offsetTop - elements.chatMessages.offsetTop - 60);
  }

  function removeElementById(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
  }

  // ==========================================
  // Sessions Management
  // ==========================================
  function isChatEmpty() {
    return document.querySelector('.chat-layout').classList.contains('is-empty');
  }

  function setChatEmpty(empty) {
    document.querySelector('.chat-layout').classList.toggle('is-empty', empty);
  }

  function setSessionTitle(title) {
    activeSessionTitle = title || 'محادثة جديدة';
    elements.labelActiveSession.textContent = t(activeSessionTitle);
  }

  async function loadSessions(shouldRenderActive = false) {
    if (!pyApi) return;
    try {
      sessions = await pyApi.get_sessions();
      const active = sessions.find(s => s.id === activeSessionId) || sessions.find(s => s.is_active) || sessions[0];
      if (active) setSessionTitle(active.title);
      if (shouldRenderActive && active) {
        activeSessionId = active.id;
        await renderSessionMessages(activeSessionId);
      }
      renderHistoryList(sessions);
    } catch (e) {
      console.error('Error loading sessions:', e);
    }
  }

  function renderHistoryList(sessionsList) {
    elements.historyList.innerHTML = '';
    if (!sessionsList || sessionsList.length === 0) {
      elements.historyList.innerHTML = `<p class="history-empty">${escapeHtml(t('ما في محادثات سابقة.'))}</p>`;
      return;
    }
    sessionsList.forEach(s => {
      const row = document.createElement('div');
      row.className = `history-item ${s.id === activeSessionId ? 'active' : ''}`;
      row.innerHTML = `
        <button type="button" class="history-info">
          <span class="hist-title" dir="auto">${escapeHtml(t(s.title || 'محادثة جديدة'))}</span>
          <span class="hist-meta">${escapeHtml(t('{date}، عدد الرسائل {n}', { date: s.created_at || '', n: s.message_count }))}</span>
        </button>
        <button type="button" class="btn-icon" title="${escapeHtml(t('حذف المحادثة'))}" aria-label="${escapeHtml(t('حذف المحادثة'))}">${icon('icon-trash')}</button>`;
      row.querySelector('.history-info').addEventListener('click', () => switchToSession(s.id));
      row.querySelector('.btn-icon').addEventListener('click', () => deleteSession(s.id));
      elements.historyList.appendChild(row);
    });
  }

  async function switchToSession(sessionId) {
    if (!pyApi) return;
    activeSessionId = sessionId;
    toggleHistoryDrawer();
    await renderSessionMessages(sessionId);
    loadSessions(false);
  }

  async function renderSessionMessages(sessionId) {
    if (!pyApi) return;
    elements.chatMessages.innerHTML = '';
    try {
      const sess = await pyApi.switch_session(sessionId);
      if (sess && sess.title) setSessionTitle(sess.title);
      if (sess && sess.messages && sess.messages.length > 0) {
        sess.messages.forEach(msg => {
          if (msg.sender === 'user') {
            appendUserBubble(msg.text);
          } else if (msg.sender === 'ai' && msg.payload) {
            appendAiReportCard(msg.payload);
          }
        });
      } else {
        renderEmptyChatState();
      }
    } catch (e) {
      console.error('Error rendering session messages:', e);
    }
  }

  function renderEmptyChatState() {
    if (!elements.chatMessages) return;
    setChatEmpty(true);
    elements.chatMessages.innerHTML = `
      <div class="empty-chat">
        <strong>${escapeHtml(t('شو بدك تعرف من بياناتك؟'))}</strong>
        <span>${escapeHtml(t('اسأل بكلامك، والجواب بينحسب من بياناتك على هذا الجهاز.'))}</span>
      </div>
      <section class="day-brief hidden" id="day-brief" aria-live="polite"></section>`;
    renderQuickSuggestions(homeQuestions);
    loadDayBrief();
  }

  // The summary of the day, shown before any question is asked
  async function loadDayBrief() {
    if (!pyApi || typeof pyApi.get_daily_brief !== 'function') return;
    const brief = await pyApi.get_daily_brief().catch(() => null);
    const box = document.getElementById('day-brief');
    if (!box || !brief || !brief.actions || !brief.actions.length) return;
    const icons = { action: 'icon-check', tip: 'icon-bulb', warning: 'icon-alert' };
    box.innerHTML = `
      <div class="day-brief-head"><strong>${escapeHtml(brief.title)}</strong><span>${escapeHtml(brief.summary || '')}</span></div>
      <ul class="advisory-actions-list">${brief.actions.map(act => `
        <li class="advisory-action-item ${escapeHtml(act.type || 'action')}">${icon(icons[act.type] || 'icon-check')}
          <div><div class="advisory-item-title">${escapeHtml(act.title)}</div><div class="advisory-item-text">${escapeHtml(act.text)}</div></div>
        </li>`).join('')}</ul>`;
    box.classList.remove('hidden');
    if (brief.questions && brief.questions.length) {
      renderQuickSuggestions([...brief.questions, ...homeQuestions.filter(q => !brief.questions.includes(q))].slice(0, 6));
    }
  }

  async function createNewSession() {
    if (!pyApi) return;
    try {
      const sess = await pyApi.new_session();
      activeSessionId = sess.id;
      setSessionTitle(sess.title);
      renderEmptyChatState();
      if (isHistoryOpen) toggleHistoryDrawer();
      await loadSessions(false);
      switchTab('tab-chat');
      elements.chatInput.focus();
    } catch (e) {
      console.error('Error creating new session:', e);
    }
  }

  async function deleteSession(sessionId) {
    if (!pyApi) return;
    try {
      const res = await pyApi.delete_session(sessionId);
      if (res && res.sessions) {
        sessions = res.sessions;
        if (activeSessionId === sessionId && res.active_session) {
          activeSessionId = res.active_session.id;
          await renderSessionMessages(activeSessionId);
        }
        renderHistoryList(sessions);
      }
    } catch (e) {
      console.error('Error deleting session:', e);
    }
  }

  async function clearAllSessions() {
    if (!pyApi) return;
    const confirmed = await showConfirmModal(
      t('مسح كل المحادثات؟'),
      t('رح تنمسح كل المحادثات السابقة، وما بترجع.'),
      t('مسح الكل'),
      true
    );
    if (!confirmed) return;
    try {
      const res = await pyApi.clear_all_sessions();
      if (res && res.active_session) {
        activeSessionId = res.active_session.id;
        setSessionTitle(res.active_session.title);
        renderEmptyChatState();
        renderHistoryList(res.sessions || []);
        showToast(t('انمسحت كل المحادثات.'), 'success');
      }
    } catch (e) {
      console.error('Error clearing sessions:', e);
    }
  }

  // ==========================================
  // Financial Charts (Chart.js)
  // ==========================================
  async function loadChartsData() {
    if (!pyApi || typeof Chart === 'undefined') return;
    try {
      const data = await pyApi.get_charts_data();
      const titles = [
        ['title-chart-trend', data.sales_trend, 'المبيعات كل شهر'],
        ['title-chart-top', data.top_products, 'الأصناف الأكثر مبيعاً'],
        ['title-chart-categories', data.categories, data.categories && data.categories.by === 'branch' ? 'المبيعات حسب الفرع' : 'المبيعات حسب القسم']
      ];
      titles.forEach(([id, chart, fallback]) => {
        document.getElementById(id).textContent = (chart && chart.title) || t(fallback);
      });
      renderTrendChart(data.sales_trend);
      renderTopProductsChart(data.top_products);
      renderCategoriesChart(data.categories);
      await loadChartSuggestions();
      if (pyApi.get_period_comparison) {
        renderPeriodComparison(await pyApi.get_period_comparison(), currentCurrencySymbol);
      }
    } catch (e) {
      console.error('Error loading charts data:', e);
    }
  }

  const barLabels = {
    id: 'barLabels',
    afterDatasetsDraw(chart) {
      if (!chart.options.plugins.valueLabels) return;
      const { ctx } = chart;
      const rtl = document.documentElement.dir === 'rtl';
      ctx.save();
      ctx.font = '600 12px Cairo, sans-serif';
      ctx.fillStyle = cssColor('--ink');
      ctx.textBaseline = 'middle';
      ctx.direction = 'ltr';
      ctx.textAlign = rtl ? 'right' : 'left';
      chart.getDatasetMeta(0).data.forEach((bar, i) => {
        ctx.fillText(formatNumber(chart.data.datasets[0].data[i]), bar.x + (rtl ? -7 : 7), bar.y);
      });
      ctx.restore();
    }
  };

  function cssColor(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function formatNumber(value) {
    return Number(value || 0).toLocaleString('en-US', { maximumFractionDigits: Math.abs(value) >= 1000 ? 0 : 2 });
  }

  function chartOptions(extra) {
    Chart.defaults.font.family = 'Cairo, sans-serif';
    Chart.defaults.font.size = 12;
    Chart.defaults.color = cssColor('--ink-2');
    const rtl = document.documentElement.dir === 'rtl';
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: matchMedia('(prefers-reduced-motion: reduce)').matches ? false : { duration: 350 },
      ...extra,
      plugins: {
        legend: { display: false },
        tooltip: {
          rtl,
          textDirection: rtl ? 'rtl' : 'ltr',
          backgroundColor: cssColor('--ink'),
          titleColor: cssColor('--paper'),
          bodyColor: cssColor('--paper'),
          padding: 10,
          cornerRadius: 6,
          displayColors: false
        },
        ...(extra.plugins || {})
      }
    };
  }

  // أعمدة أفقية مرتبة: أسماء الأصناف بتنقرأ كاملة، والرقم مكتوب بآخر العمود
  function drawBars(canvas, labels, values, name) {
    const rtl = document.documentElement.dir === 'rtl';
    const ctx = canvas.getContext('2d');
    ctx.font = '600 12px Cairo, sans-serif';
    const room = Math.ceil(Math.max(0, ...values.map(v => ctx.measureText(formatNumber(v)).width))) + 14; // for the number after the longest bar
    return new Chart(ctx, {
      type: 'bar',
      data: { labels, datasets: [{ label: name, data: values, backgroundColor: cssColor('--c1'), borderRadius: 4, borderSkipped: 'start', maxBarThickness: 22, categoryPercentage: 0.72 }] },
      plugins: [barLabels],
      options: chartOptions({
        indexAxis: 'y',
        plugins: { valueLabels: true },
        layout: { padding: rtl ? { left: room } : { right: room } },
        scales: {
          x: { reverse: rtl, display: false },
          y: { position: rtl ? 'right' : 'left', grid: { display: false }, border: { color: cssColor('--rule-strong') }, ticks: { color: cssColor('--ink') } }
        }
      })
    });
  }

  function drawLine(canvas, labels, values, name) {
    return new Chart(canvas.getContext('2d'), {
      type: 'line',
      data: { labels: labels.map(l => String(l).replace(/[()]/g, '').split(/ (?=حتى|to day)/)), datasets: [{ label: name, data: values, borderColor: cssColor('--c1'), borderWidth: 2, tension: 0, pointRadius: 4, pointHoverRadius: 6, pointBackgroundColor: cssColor('--c1'), pointBorderColor: cssColor('--sheet'), pointBorderWidth: 2 }] },
      options: chartOptions({
        interaction: { mode: 'index', intersect: false },
        scales: {
          x: { grid: { display: false }, border: { color: cssColor('--rule-strong') }, ticks: { maxRotation: 0, autoSkipPadding: 12 } },
          y: { beginAtZero: true, grid: { color: cssColor('--rule') }, border: { display: false }, ticks: { maxTicksLimit: 6, callback: v => formatNumber(v) } }
        }
      })
    });
  }

  function drawShares(canvas, labels, values) {
    const colors = ['--c1', '--c2', '--c3', '--c4', '--c5', '--c6'].map(cssColor);
    const total = values.reduce((a, b) => a + Number(b || 0), 0) || 1;
    const rtl = document.documentElement.dir === 'rtl';
    return new Chart(canvas.getContext('2d'), {
      type: 'doughnut',
      data: { labels: labels.map((l, i) => `\u2068${l}\u2069 (${Math.round((values[i] / total) * 100)}%)`), datasets: [{ data: values, backgroundColor: colors, borderColor: cssColor('--sheet'), borderWidth: 2 }] },
      options: chartOptions({
        plugins: { legend: { position: rtl ? 'right' : 'left', rtl, textDirection: rtl ? 'rtl' : 'ltr', labels: { color: cssColor('--ink'), boxWidth: 12, boxHeight: 12, padding: 12 } } }
      })
    });
  }

  function renderTrendChart(trend) {
    if (!elements.canvasTrend) return;
    if (charts.trend) charts.trend.destroy();
    charts.trend = drawLine(elements.canvasTrend, trend.labels || [], trend.data || [], trend.title || t('المبيعات'));
  }

  function renderTopProductsChart(top) {
    if (!elements.canvasTop) return;
    if (charts.top) charts.top.destroy();
    charts.top = drawBars(elements.canvasTop, top.labels || [], top.data || [], top.title || t('القطع المباعة'));
  }

  function renderCategoriesChart(cats) {
    if (!elements.canvasCategories) return;
    if (charts.categories) charts.categories.destroy();
    charts.categories = drawBars(elements.canvasCategories, cats.labels || [], cats.data || [], cats.title || t('المبيعات'));
  }

  // ==========================================
  // Interactive AI Chart Studio
  // ==========================================
  async function handleGenerateCustomChart(promptText = null) {
    if (!pyApi) return;
    const prompt = (promptText || (elements.inputChartPrompt ? elements.inputChartPrompt.value : '')).trim();
    if (!prompt) {
      showToast(t('اكتب شو بدك ترسم أول.'), 'warning');
      return;
    }
    elements.btnGenerateCustomChart.disabled = true;
    elements.btnGenerateCustomChart.textContent = t('لحظة...');
    try {
      const res = await pyApi.generate_custom_chart(prompt);
      if (res && res.success) {
        elements.aiCustomChartContainer.classList.remove('hidden');
        elements.aiCustomChartTitle.textContent = res.title || prompt;
        elements.aiCustomChartSummary.textContent = plain(res.summary);
        lastCustomChart = res;
        renderCustomChart(res);
        renderChartDynamicSuggestions(res.suggested_charts);
        elements.aiCustomChartContainer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      } else {
        showToast(res.error || t('ما قدرت أرسم هذا الطلب.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    } finally {
      elements.btnGenerateCustomChart.disabled = false;
      elements.btnGenerateCustomChart.textContent = t('ارسم');
    }
  }

  function renderCustomChart(cfg) {
    if (!elements.canvasCustomChart) return;
    if (charts.custom) charts.custom.destroy();
    const labels = cfg.labels || [];
    const values = cfg.values || [];
    const isShare = cfg.chart_type === 'doughnut' || cfg.chart_type === 'pie';
    const overTime = labels.length > 2 && labels.every(l => /^\d{4}([-/]\d{1,2}){0,2}( |$)/.test(String(l)));
    const name = cfg.metric_name || t('القيمة');
    elements.canvasCustomChart.parentElement.classList.toggle('is-share', isShare && !overTime && labels.length <= 6);
    charts.custom = cfg.chart_type === 'line' || overTime ? drawLine(elements.canvasCustomChart, labels, values, name)
      : isShare && labels.length <= 6 ? drawShares(elements.canvasCustomChart, labels, values)
        : drawBars(elements.canvasCustomChart, labels, values, name);
  }

  async function exportChartToImage(canvasElement, chartTitle = 'chart') {
    try {
      const box = canvasElement.getBoundingClientRect();
      const [pad, head, scale] = [24, 64, 2];
      const [totalW, totalH] = [box.width + pad * 2, box.height + head + pad];
      const image = document.createElement('canvas');
      image.width = totalW * scale;
      image.height = totalH * scale;
      const ctx = image.getContext('2d');
      ctx.scale(scale, scale);
      ctx.fillStyle = cssColor('--sheet');
      ctx.fillRect(0, 0, totalW, totalH);

      // العنوان بجهة بداية اللغة، واسم الشركة بالجهة الثانية
      const rtl = document.documentElement.dir === 'rtl';
      const write = (text, atStart, font, color) => {
        ctx.font = font;
        ctx.fillStyle = color;
        ctx.direction = rtl ? 'rtl' : 'ltr';
        ctx.textAlign = atStart ? 'start' : 'end';
        ctx.fillText(text, atStart === rtl ? totalW - pad : pad, 36);
        return ctx.measureText(text).width;
      };
      const mark = (currentBranding && currentBranding.watermark_text) || 'Store AI';
      const markWidth = write(mark, false, '12px Cairo, sans-serif', cssColor('--ink-2'));
      let title = String(chartTitle);
      ctx.font = 'bold 16px Cairo, sans-serif';
      while (title.length > 4 && ctx.measureText(title).width > totalW - pad * 3 - markWidth) title = `${title.slice(0, -2)}…`;
      write(title, true, 'bold 16px Cairo, sans-serif', cssColor('--ink'));
      ctx.fillStyle = cssColor('--pine');
      ctx.fillRect(pad, 48, totalW - pad * 2, 1);
      ctx.fillRect(pad, 51, totalW - pad * 2, 1);
      ctx.drawImage(canvasElement, pad, head, box.width, box.height);

      const name = String(chartTitle).replace(/[/\\?%*:|"<>]/g, '_').trim() || 'chart';
      const res = await pyApi.save_chart_image(image.toDataURL('image/png'), name);
      if (res && res.success) showToast(res.message, 'success');
      else if (res && res.error) showToast(res.error, 'error');
    } catch (err) {
      console.error('Error exporting chart image:', err);
      showToast(t('صار خطأ: {error}', { error: err }), 'error');
    }
  }

  // ==========================================
  // Dynamic AI Chart Suggestions
  // ==========================================
  async function loadChartSuggestions() {
    if (!pyApi) return;
    try {
      const suggestions = await pyApi.get_chart_suggestions();
      if (suggestions && suggestions.length > 0) {
        renderChartDynamicSuggestions(suggestions);
      }
    } catch (e) {
      console.error('Error loading chart suggestions:', e);
    }
  }

  function renderChartDynamicSuggestions(suggestions) {
    if (!elements.chartSuggestionsContainer || !suggestions || !suggestions.length) return;
    elements.chartSuggestionsContainer.innerHTML = '';
    suggestions.forEach(prompt => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'chart-preset-pill';
      btn.textContent = prompt;
      btn.addEventListener('click', () => {
        elements.inputChartPrompt.value = prompt;
        handleGenerateCustomChart(prompt);
      });
      elements.chartSuggestionsContainer.appendChild(btn);
    });
  }

  // ==========================================
  // Low Stock Tab
  // ==========================================
  async function loadLowStockData() {
    if (!pyApi) return;
    try {
      const days = Number(elements.poCoverageDays ? elements.poCoverageDays.value : 14) || 14;
      const [res, poRes] = await Promise.all([
        pyApi.get_low_stock(),
        pyApi.get_reorder_po ? pyApi.get_reorder_po(days) : Promise.resolve(null),
      ]);
      currentLowStockData = res.items || [];
      currentPoQtyMap = {};
      if (poRes && poRes.items) {
        poRes.items.forEach(p => {
          const key = `${p.product_code || ''}::${p.product_name || ''}::${p.branch_name || ''}`;
          currentPoQtyMap[key] = p.suggested_order_qty;
        });
        // صنف غير موجود بأمر الشراء لا يحتاج طلب
        currentLowStockData.forEach(it => {
          currentPoQtyMap[`${it.product_code || ''}::${it.product_name || ''}::${it.branch_name || ''}`] ??= 0;
        });
        const known = poRes.has_cost_data && poRes.estimated_total_cost !== '••••';
        const numbers = { items: poRes.total_items || 0, units: formatNumber(poRes.total_units_to_order), cost: `${formatNumber(poRes.estimated_total_cost)} ${currentCurrencySymbol}`.trim() };
        elements.poSummaryPill.textContent = known
          ? t('لازم تطلب {units} قطعة من {items} صنف، بتكلفة تقريباً {cost}', numbers)
          : t('لازم تطلب {units} قطعة من {items} صنف', numbers);
      }
      filterLowStock(elements.lowStockSearch.value);
    } catch (e) {
      console.error('Error loading low stock:', e);
    }
  }

  function renderLowStockTable(items) {
    elements.tbodyLowStock.innerHTML = '';
    if (!items || items.length === 0) {
      const searching = currentLowStockData.length > 0;
      elements.tbodyLowStock.innerHTML = `<tr><td colspan="8" class="cell-empty">${escapeHtml(searching
        ? t('ما في صنف بهذا الاسم بين النواقص.') : t('ما في نواقص: كل الأصناف فوق حد الأمان.'))}</td></tr>`;
      return;
    }

    items.forEach(it => {
      const tr = document.createElement('tr');
      const qtyVal = Number(it.current_stock ?? it.quantity ?? it.qty ?? 0);
      const minVal = Number(it.safety_limit ?? it.min_reorder_level ?? it.min_limit ?? 5);
      const isOut = qtyVal <= 0;
      const poKey = `${it.product_code || ''}::${it.product_name || ''}::${it.branch_name || ''}`;
      const orderQty = currentPoQtyMap[poKey] ?? it.needed_units ?? Math.max(1, minVal * 2 - qtyVal);

      const estDays = it.estimated_days ?? (isOut ? 0 : null);
      let urgencyClass = 'tag-out';
      if (!isOut && estDays === null) {
        urgencyClass = '';
      } else if (!isOut && estDays > 7) {
        urgencyClass = 'tag-fine';
      } else if (!isOut && estDays > 3) {
        urgencyClass = 'tag-soon';
      }
      const urgencyText = isOut ? '-' : plain(it.urgency_badge) || t('لا توجد بيانات سحب');

      const costDisplay = it.cost_price === '••••'
        ? '••••'
        : (it.cost_price !== undefined && it.cost_price !== null ? `${formatNumber(it.cost_price)} ${currentCurrencySymbol}`.trim() : '-');

      tr.innerHTML = `
        <td><span class="tag ${isOut ? 'tag-out' : 'tag-soon'}">${escapeHtml(isOut ? t('خلص') : t('قرّب يخلص'))}</span></td>
        <td><div class="cell-strong"><bdi>${escapeHtml(it.name || it.item_name || it.product_name || '-')}</bdi></div><div class="cell-sub"><bdi>${escapeHtml(it.branch_name || '')}</bdi></div></td>
        <td><bdi>${escapeHtml(it.category || it.category_name || it.dept || '-')}</bdi></td>
        <td class="num cell-strong">${formatNumber(qtyVal)}</td>
        <td>${isOut ? '-' : `<span class="tag ${urgencyClass}">${escapeHtml(urgencyText)}</span>`}</td>
        <td class="num">${formatNumber(minVal)}</td>
        <td class="num cell-strong">${orderQty > 0 ? formatNumber(orderQty) : '-'}</td>
        <td class="num"><bdi>${escapeHtml(costDisplay)}</bdi></td>`;
      elements.tbodyLowStock.appendChild(tr);
    });
  }

  function filterLowStock(query) {
    const q = (query || '').trim().toLowerCase();
    if (!q) {
      renderLowStockTable(currentLowStockData);
      return;
    }
    const filtered = currentLowStockData.filter(it => {
      const name = String(it.name || it.item_name || it.product_name || '').toLowerCase();
      const cat = String(it.category || it.category_name || it.dept || '').toLowerCase();
      const branch = String(it.branch_name || it.branch || '').toLowerCase();
      const code = String(it.product_code || it.code || it.sku || '').toLowerCase();
      return name.includes(q) || cat.includes(q) || branch.includes(q) || code.includes(q);
    });
    renderLowStockTable(filtered);
  }

  async function exportLowStockToExcel() {
    if (!pyApi || currentLowStockData.length === 0) return;
    const headers = ['الحالة', 'الصنف', 'الفرع', 'القسم', 'الرصيد', 'متى بيخلص', 'حد الأمان', 'اطلب', 'سعر التكلفة'].map(h => t(h));
    const rows = currentLowStockData.map(it => {
      const qty = it.current_stock || it.quantity || it.qty || 0;
      const least = it.safety_limit || it.min_reorder_level || it.min_limit || 5;
      return [
        qty <= 0 ? t('خلص') : t('قرّب يخلص'),
        it.name || it.item_name || it.product_name || '',
        it.branch_name || '',
        it.category || it.category_name || it.dept || '',
        qty,
        plain(it.urgency_badge) || '-',
        least,
        currentPoQtyMap[`${it.product_code || ''}::${it.product_name || ''}::${it.branch_name || ''}`] ?? it.needed_units ?? Math.max(0, least - qty),
        it.cost_price || ''
      ];
    });
    exportReportToExcel(t('كشف النواقص'), headers, rows);
  }

  // ==========================================
  // Table Explorer Tab
  // ==========================================
  async function loadExplorerTables() {
    if (!pyApi) return;
    try {
      const tables = await pyApi.get_explorer_tables();
      elements.selectExplorerTable.innerHTML = '';
      if (!tables || tables.length === 0) {
        elements.selectExplorerTable.innerHTML = `<option value="">${escapeHtml(t('ما في جداول'))}</option>`;
        return;
      }
      tables.forEach(tbl => {
        const opt = document.createElement('option');
        opt.value = tbl;
        opt.textContent = tbl;
        elements.selectExplorerTable.appendChild(opt);
      });
      loadTableData(tables[0], 0);
    } catch (e) {
      console.error('Error loading explorer tables:', e);
    }
  }

  async function loadTableData(tableName, offset = 0) {
    if (!pyApi || !tableName) return;
    try {
      const limit = currentExplorerData.limit || 100;
      const safeOffset = Math.max(0, Number(offset) || 0);
      const res = await pyApi.get_table_data(tableName, limit, safeOffset);
      const totalTableRows = Number(res.total_table_rows ?? res.total_rows ?? 0);
      currentExplorerData = {
        table: tableName,
        headers: res.columns || [],
        rows: res.rows || [],
        offset: safeOffset,
        limit: limit,
        totalTableRows: totalTableRows
      };
      if (elements.badgeTableRows) {
        elements.badgeTableRows.textContent = t('عدد السطور {n}', { n: formatNumber(totalTableRows) });
      }
      renderExplorerTable(res.columns || [], res.rows || []);
      updateExplorerPagination(totalTableRows, safeOffset, limit);
    } catch (e) {
      console.error('Error loading table data:', e);
    }
  }

  function updateExplorerPagination(totalRows, offset, limit) {
    const totalPages = Math.max(1, Math.ceil((totalRows || 0) / (limit || 100)));
    const currentPage = Math.min(totalPages, Math.floor((offset || 0) / (limit || 100)) + 1);
    elements.explorerPageInfo.textContent = t('صفحة {page} من {pages}', { page: currentPage, pages: totalPages });
    elements.btnExplorerPrev.disabled = (offset || 0) <= 0;
    elements.btnExplorerNext.disabled = ((offset || 0) + (limit || 100)) >= (totalRows || 0);
  }

  function renderExplorerTable(columns, rows) {
    if (!columns || columns.length === 0) {
      elements.theadExplorer.innerHTML = '';
      elements.tbodyExplorer.innerHTML = `<tr><td class="cell-empty">${escapeHtml(t('الجدول فاضي.'))}</td></tr>`;
      return;
    }
    const num = numericColumns(columns, rows).map(n => (n ? ' class="num"' : ''));
    elements.theadExplorer.innerHTML = `<tr>${columns.map((c, i) => `<th${num[i]}><bdi>${escapeHtml(c)}</bdi></th>`).join('')}</tr>`;
    elements.tbodyExplorer.innerHTML = rows.map(row => `<tr>${row.map((v, i) => `<td${num[i]}><bdi>${escapeHtml(v)}</bdi></td>`).join('')}</tr>`).join('');
  }

  async function exportExplorerTableToExcel() {
    if (!pyApi || !currentExplorerData.table) return;
    try {
      const res = typeof pyApi.export_explorer_excel === 'function'
        ? await pyApi.export_explorer_excel(currentExplorerData.table)
        : await pyApi.export_excel(currentExplorerData.table, currentExplorerData.headers, currentExplorerData.rows);
      if (res && res.success) {
        showToast(res.message, 'success');
      } else {
        showToast(res?.error || t('ما قدرت أصدّر الملف.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  // ==========================================
  // Excel & PDF Export RPC
  // ==========================================
  async function exportReportToExcel(title, headers, rows) {
    if (!pyApi) return;
    try {
      const res = await pyApi.export_excel(title, headers, rows);
      if (res && res.success) {
        showToast(res.message, 'success');
      } else {
        showToast(res?.error || t('ما قدرت أصدّر الملف.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  async function exportReportToPdf(title, headers, rows, summary = '', lang = '') {
    if (!pyApi || typeof pyApi.export_pdf !== 'function') return;
    try {
      const res = await pyApi.export_pdf(title, headers || [], rows || [], summary || '', lang);
      if (res && res.success) {
        showToast(res.message, 'success');
      } else {
        showToast(res?.error || t('ما قدرت أصدّر الملف.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  // ==========================================
  // Customizable Keyboard Shortcuts System
  // ==========================================
  const SHORTCUTS_STORAGE_KEY = 'ai_store_shortcuts_config_v2';

  const DEFAULT_SHORTCUTS = {
    enabled: true,
    bindings: {
      focus_chat: { key: 'k', ctrl: true, alt: false, shift: false, label: 'Ctrl + K' },
      open_charts: { key: '2', ctrl: true, alt: false, shift: false, label: 'Ctrl + 2' },
      open_low_stock: { key: '3', ctrl: true, alt: false, shift: false, label: 'Ctrl + 3' },
      sync_data: { key: 'r', ctrl: true, alt: false, shift: true, label: 'Ctrl + Shift + R' },
      new_session: { key: 'n', ctrl: true, alt: false, shift: false, label: 'Ctrl + N' },
      open_settings: { key: ',', ctrl: true, alt: false, shift: false, label: 'Ctrl + ,' }
    }
  };

  let activeRecordingAction = null;
  let recordingAbortController = null;

  function loadShortcutsConfig() {
    try {
      const raw = localStorage.getItem(SHORTCUTS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        return {
          enabled: parsed.enabled !== undefined ? parsed.enabled : true,
          bindings: Object.assign({}, DEFAULT_SHORTCUTS.bindings, parsed.bindings || {})
        };
      }
    } catch (e) {
      console.error('Error reading shortcuts config:', e);
    }
    return JSON.parse(JSON.stringify(DEFAULT_SHORTCUTS));
  }

  function saveShortcutsConfig(cfg) {
    try {
      localStorage.setItem(SHORTCUTS_STORAGE_KEY, JSON.stringify(cfg));
    } catch (e) {
      console.error('Error saving shortcuts config:', e);
    }
    saveUiSettings({ shortcuts: cfg });
  }

  function formatShortcutHtml(binding) {
    if (!binding) return '<kbd>-</kbd>';
    const parts = [];
    if (binding.ctrl) parts.push('Ctrl');
    if (binding.alt) parts.push('Alt');
    if (binding.shift) parts.push('Shift');
    let k = (binding.key || '').toUpperCase();
    if (['CONTROL', 'ALT', 'SHIFT'].includes(k)) k = 'K';
    parts.push(k);
    return parts.map(p => `<kbd>${p}</kbd>`).join(' + ');
  }

  function updateShortcutsUI() {
    const cfg = loadShortcutsConfig();
    const toggle = document.getElementById('toggle-shortcuts-enabled');
    if (toggle) toggle.checked = !!cfg.enabled;
    for (const [action, binding] of Object.entries(cfg.bindings || {})) {
      const badge = document.getElementById(`badge-key-${action}`);
      if (badge) badge.innerHTML = formatShortcutHtml(binding);
    }
  }

  function startRecordingShortcut(action, btnElement) {
    if (activeRecordingAction && recordingAbortController) {
      recordingAbortController.abort();
    }

    activeRecordingAction = action;
    recordingAbortController = new AbortController();
    const { signal } = recordingAbortController;

    btnElement.textContent = t('اضغط الأزرار الجديدة، أو Esc للإلغاء');
    btnElement.classList.add('recording');

    const finish = () => {
      if (recordingAbortController) {
        recordingAbortController.abort();
      }
      btnElement.textContent = t('تغيير');
      btnElement.classList.remove('recording');
      activeRecordingAction = null;
      recordingAbortController = null;
      updateShortcutsUI();
    };

    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        finish();
        return;
      }

      // Ignore lone modifier keys
      if (['Control', 'Shift', 'Alt', 'Meta', 'CapsLock', 'Tab'].includes(e.key)) {
        return;
      }

      e.preventDefault();
      e.stopPropagation();

      const newBinding = {
        key: e.key.toLowerCase(),
        ctrl: !!(e.ctrlKey || e.metaKey),
        alt: !!e.altKey,
        shift: !!e.shiftKey
      };

      // Default to Ctrl if no modifier pressed (unless function key)
      if (!newBinding.ctrl && !newBinding.alt && !e.key.startsWith('F')) {
        newBinding.ctrl = true;
      }

      const cfg = loadShortcutsConfig();
      if (!cfg.bindings) cfg.bindings = {};

      const conflictAction = Object.entries(cfg.bindings).find(([otherAct, b]) => {
        if (otherAct === action || !b) return false;
        return !!b.ctrl === newBinding.ctrl
          && !!b.alt === newBinding.alt
          && !!b.shift === newBinding.shift
          && String(b.key || '').toLowerCase() === newBinding.key;
      });
      if (conflictAction) {
        showToast(t('هذا الاختصار مستخدم لإشي ثاني. اختر أزرار ثانية.'), 'warning');
        finish();
        return;
      }

      cfg.bindings[action] = newBinding;
      saveShortcutsConfig(cfg);

      finish();
    }, { signal, capture: true, once: false });
  }

  function initShortcutsManager() {
    updateShortcutsUI();

    // Toggle switch
    const toggle = document.getElementById('toggle-shortcuts-enabled');
    if (toggle) {
      toggle.addEventListener('change', () => {
        const cfg = loadShortcutsConfig();
        cfg.enabled = toggle.checked;
        saveShortcutsConfig(cfg);
        updateShortcutsUI();
      });
    }

    // Change buttons
    document.querySelectorAll('.btn-change-shortcut').forEach(btn => {
      btn.addEventListener('click', () => {
        const action = btn.getAttribute('data-action');
        if (action) {
          startRecordingShortcut(action, btn);
        }
      });
    });

    // Reset button
    const btnReset = document.getElementById('btn-reset-shortcuts');
    if (btnReset) {
      btnReset.addEventListener('click', () => {
        saveShortcutsConfig(JSON.parse(JSON.stringify(DEFAULT_SHORTCUTS)));
        updateShortcutsUI();
        showToast(t('رجعت الاختصارات الأصلية.'), 'success');
      });
    }

    // Global Keydown Handler
    window.addEventListener('keydown', (e) => {
      if (activeRecordingAction) return;

      const cfg = loadShortcutsConfig();
      if (!cfg.enabled || !cfg.bindings) return;

      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : '';
      const isInput = activeTag === 'input' || activeTag === 'textarea';

      const match = (b) => {
        if (!b) return false;
        const ctrlMatch = !!b.ctrl === (e.ctrlKey || e.metaKey);
        const altMatch = !!b.alt === e.altKey;
        const shiftMatch = !!b.shift === e.shiftKey;
        const keyMatch = (b.key || '').toLowerCase() === e.key.toLowerCase();
        return ctrlMatch && altMatch && shiftMatch && keyMatch;
      };

      if (match(cfg.bindings.focus_chat)) {
        e.preventDefault();
        switchTab('tab-chat');
        if (elements.chatInput) {
          elements.chatInput.focus();
          elements.chatInput.select();
        }
        return;
      }

      // If typing in input and no Ctrl/Alt was pressed, don't trigger
      if (isInput && !e.ctrlKey && !e.altKey && !e.metaKey) {
        return;
      }

      if (match(cfg.bindings.open_charts)) {
        e.preventDefault();
        switchTab('tab-charts');
        return;
      }

      if (match(cfg.bindings.open_low_stock)) {
        e.preventDefault();
        switchTab('tab-low-stock');
        return;
      }

      if (match(cfg.bindings.sync_data)) {
        e.preventDefault();
        if (elements.btnHeaderSync) elements.btnHeaderSync.click();
        return;
      }

      if (match(cfg.bindings.new_session)) {
        e.preventDefault();
        if (elements.btnNewSession) elements.btnNewSession.click();
        return;
      }

      if (match(cfg.bindings.open_settings)) {
        e.preventDefault();
        openSetupWizard(false);
        return;
      }
    });
  }

  // ==========================================
  // Setup Wizard Modal
  // ==========================================
  let isWizardFirstRun = false;

  function openSetupWizard(isFirstRun = false) {
    isWizardFirstRun = (isFirstRun === true);
    loadAiStatus();
    loadSourceInfo();
    loadImportReport().catch(e => console.warn('Import report failed:', e));
    loadCommercialState();
    updateShortcutsUI();

    if (elements.wizardWelcomeBanner) {
      if (isWizardFirstRun) {
        elements.wizardWelcomeBanner.classList.remove('hidden');
      } else {
        elements.wizardWelcomeBanner.classList.add('hidden');
      }
    }

    // أول تشغيل: ما في إشي يرجعله قبل ما يربط بيانات، فما في زر إغلاق
    if (elements.btnCloseWizard) {
      elements.btnCloseWizard.style.display = isWizardFirstRun ? 'none' : '';
    if (isWizardFirstRun) openSettingsPane('settings-data');
    }

    elements.wizardModal.classList.add('open');
  }

  function closeSetupWizard() {
    if (recordingAbortController) {
      recordingAbortController.abort();
      recordingAbortController = null;
      activeRecordingAction = null;
      document.querySelectorAll('.btn-change-shortcut.recording').forEach(b => {
        b.textContent = t('تغيير');
        b.classList.remove('recording');
      });
    }
    if (elements.wizardConnStatus) {
      elements.wizardConnStatus.textContent = '';
      elements.wizardConnStatus.className = 'wizard-conn-status';
    }
    elements.wizardModal.classList.remove('open');
  }

  function collectWizardConnectionParams() {
    const activeBtn = document.querySelector('.wizard-src-btn.active');
    const rawBtnType = activeBtn ? activeBtn.getAttribute('data-src-type') : 'excel';
    let srcType = rawBtnType;
    let filePath = (elements.wizardFilePath ? elements.wizardFilePath.value : '').trim();
    let cloudConfig = null;

    if (rawBtnType === 'sqlserver') {
      const dbType = (document.getElementById('wizard-sql-type')?.value || 'sqlserver').trim();
      const rawPort = parseInt(document.getElementById('wizard-sql-port')?.value || '', 10);
      const sqlHost = (document.getElementById('wizard-sql-host')?.value || '').trim() || 'localhost\\SQLEXPRESS';
      const sqlDb = (document.getElementById('wizard-sql-db')?.value || '').trim();
      const sqlUser = (document.getElementById('wizard-sql-user')?.value || '').trim();
      const sqlPass = document.getElementById('wizard-sql-pass')?.value || '';
      srcType = dbType;
      cloudConfig = {
        db_type: dbType,
        host: sqlHost,
        port: Number.isFinite(rawPort) ? rawPort : (SQL_DEFAULT_PORTS[dbType] || 1433),
        database: sqlDb,
        username: sqlUser,
        password: sqlPass
      };
      filePath = '';
    }
    return { srcType, filePath, cloudConfig };
  }

  async function handleTestWizardConnection() {
    if (!pyApi || typeof pyApi.test_data_connection !== 'function') return;
    const { srcType, filePath, cloudConfig } = collectWizardConnectionParams();
    const statusEl = elements.wizardConnStatus;
    if (['excel', 'csv', 'sqlite'].includes(srcType) && !filePath) {
      if (statusEl) {
        statusEl.textContent = t('اختر الملف أول.');
        statusEl.className = 'wizard-conn-status status-err';
      }
      return;
    }
    if (['sqlserver', 'postgres', 'mysql'].includes(srcType) && !cloudConfig?.database) {
      if (statusEl) {
        statusEl.textContent = t('اكتب اسم قاعدة البيانات أول.');
        statusEl.className = 'wizard-conn-status status-err';
      }
      return;
    }

    if (statusEl) {
      statusEl.textContent = t('بفحص الاتصال...');
      statusEl.className = 'wizard-conn-status';
    }
    if (elements.btnWizardTestConn) elements.btnWizardTestConn.disabled = true;

    try {
      const res = await pyApi.test_data_connection(srcType, filePath, cloudConfig);
      if (res && res.success) {
        if (statusEl) {
          statusEl.textContent = res.message;
          statusEl.className = 'wizard-conn-status status-ok';
        }
      } else {
        if (statusEl) {
          statusEl.textContent = res?.error || t('ما قدرت أربط هذا المصدر.');
          statusEl.className = 'wizard-conn-status status-err';
        }
      }
    } catch (e) {
      if (statusEl) {
        statusEl.textContent = t('صار خطأ: {error}', { error: e });
        statusEl.className = 'wizard-conn-status status-err';
      }
    } finally {
      if (elements.btnWizardTestConn) elements.btnWizardTestConn.disabled = false;
    }
  }

  async function handleLoadDemoData() {
    if (!pyApi) return;
    closeSetupWizard();
    showAnalyzingOverlay(t('بفتح البيانات النموذجية...'), t('الذكاء الاصطناعي بيتعرّف على الجداول. ممكن ياخذ دقيقة.'));
    try {
      const res = await pyApi.load_demo_data();
      if (res && res.success) {
        isWizardFirstRun = false;
        await refreshAllData();
        showToast(t('البيانات النموذجية جاهزة.'), 'success');
      } else {
        showToast(res?.error || t('ما قدرت أفتح البيانات النموذجية.'), 'error');
        if (isWizardFirstRun) openSetupWizard(true);
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
      if (isWizardFirstRun) openSetupWizard(true);
    } finally {
      hideAnalyzingOverlay();
    }
  }

  // A ready Excel file with the columns the program knows, for a shop that has no export to start from
  async function saveStoreTemplate() {
    if (!pyApi || typeof pyApi.save_store_template !== 'function') return;
    try {
      const res = await pyApi.save_store_template();
      showToast(res && res.success ? res.message : (res?.error || t('ما قدرت أحفظ الملف.')), res && res.success ? 'success' : 'error');
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  async function handleBrowseFile() {
    if (!pyApi) return;
    try {
      const activeBtn = document.querySelector('.wizard-src-btn.active');
      const srcType = activeBtn ? activeBtn.getAttribute('data-src-type') : 'excel';
      const selected = await pyApi.open_file_dialog(srcType);
      if (selected) {
        elements.wizardFilePath.value = selected;
      }
    } catch (e) {
      console.error('Error picking file:', e);
    }
  }

  async function loadImportReport() {
    if (!pyApi || typeof pyApi.get_import_report !== 'function' || !elements.importReport) return;
    const report = await pyApi.get_import_report();
    const tables = (report && report.tables) || [];
    elements.importReport.classList.toggle('hidden', tables.length === 0);
    const options = (selected) => report.roles
      .map(r => `<option value="${escapeHtml(r.id)}" ${r.id === selected ? 'selected' : ''}>${escapeHtml(r.label)}</option>`).join('');
    elements.importReportBody.innerHTML = tables.map(tb => `
      <div class="import-table">
        <div class="import-table-title">${escapeHtml(tb.name.replace(/_/g, ' '))} <span>${escapeHtml(t('{kind}، عدد السطور {n}', { kind: tb.kind_label, n: formatNumber(tb.rows) }))} ${tb.source ? `<bdi dir="ltr">${escapeHtml(tb.source)}</bdi>` : ''}</span></div>
        ${(tb.notes || []).map(n => `<div class="import-note">${escapeHtml(n)}</div>`).join('')}
        <div class="import-columns">
          ${tb.columns.map(c => `<label><span dir="auto" title="${escapeHtml(c.original)}">${escapeHtml(c.original.split('.').reverse().join(' / '))}</span>
            <select class="field" data-column="${escapeHtml(c.original)}" data-role="${escapeHtml(c.role)}">${options(c.role)}</select></label>`).join('')}
        </div>
      </div>`).join('');
  }

  async function saveColumnRoles() {
    if (!pyApi) return;
    const roles = {};
    elements.importReportBody.querySelectorAll('select').forEach(s => {
      if (s.value !== s.dataset.role || !(s.dataset.column in roles)) roles[s.dataset.column] = s.value;
    });
    elements.btnSaveColumns.disabled = true;
    try {
      const res = await pyApi.save_column_roles(roles);
      if (res && res.success) {
        await refreshAllData();
        await loadImportReport();
        showToast(t('انحفظت معاني الأعمدة وانقرأت البيانات من جديد.'), 'success');
      } else {
        showToast(res?.error || t('ما قدرت أحفظ معاني الأعمدة.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    } finally {
      elements.btnSaveColumns.disabled = false;
    }
  }

  async function saveSetupWizard() {
    if (!pyApi) return;
    const { srcType, filePath, cloudConfig } = collectWizardConnectionParams();

    if (!['sqlserver', 'postgres', 'mysql'].includes(srcType)) {
      if (!filePath) {
        elements.wizardConnStatus.textContent = t('اختر الملف أول.');
        elements.wizardConnStatus.className = 'wizard-conn-status status-err';
        return;
      }
    } else if (!cloudConfig?.database) {
      elements.wizardConnStatus.textContent = t('اكتب اسم قاعدة البيانات أول.');
      elements.wizardConnStatus.className = 'wizard-conn-status status-err';
      return;
    }

    closeSetupWizard();
    showAnalyzingOverlay(t('بقرأ بياناتك...'), t('الذكاء الاصطناعي بيتعرّف على الجداول. ممكن ياخذ دقيقة.'));
    try {
      const res = await pyApi.update_data_source(srcType, filePath, cloudConfig);
      if (res && res.success) {
        isWizardFirstRun = false;
        await refreshAllData();
        showToast(res.message, 'success');
      } else {
        showToast(res?.error || t('ما قدرت أربط هذا المصدر.'), 'error');
        if (isWizardFirstRun) openSetupWizard(true);
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
      if (isWizardFirstRun) openSetupWizard(true);
    } finally {
      hideAnalyzingOverlay();
    }
  }

  // ==========================================
  // Commercial Features Controllers
  // ==========================================
  function openModalDialogWithFallback(dlg, onClose) {
    if (!dlg || typeof dlg.showModal !== 'function') return;
    const opener = document.activeElement;
    let pointerDownInside = false;
    const onPointerDown = (e) => {
      const rect = dlg.getBoundingClientRect();
      pointerDownInside = e.clientX >= rect.left && e.clientX <= rect.right && e.clientY >= rect.top && e.clientY <= rect.bottom;
    };
    const onPointerUp = (e) => {
      if (!pointerDownInside && e.target === dlg) dlg.close('cancel');
    };
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      dlg.addEventListener('pointerdown', onPointerDown);
      dlg.addEventListener('pointerup', onPointerUp);
    }
    dlg.addEventListener('close', () => {
      dlg.removeEventListener('pointerdown', onPointerDown);
      dlg.removeEventListener('pointerup', onPointerUp);
      if (opener && typeof opener.focus === 'function') opener.focus();
      const queued = pendingToasts.splice(0);
      queued.forEach(t => showToast(t.message, t.type, t.durationMs));
      if (typeof onClose === 'function') onClose(dlg.returnValue);
    }, { once: true });
    dlg.showModal();
  }

  function applyBrandingState(brand) {
    if (!brand) return;
    currentBranding = brand;
    if (elements.brandLogoImg) {
      elements.brandLogoImg.src = brand.has_custom_logo && brand.logo_data_url ? brand.logo_data_url : 'assets/mark.svg';
    }
    const typing = [elements.brandCompanyInput, elements.brandSubtitleInput, elements.brandWatermarkInput].includes(document.activeElement);
    if (!typing) {  // التحديث كل عشر ثواني ما بيمسح إللي بينكتب
      if (elements.brandCompanyInput) elements.brandCompanyInput.value = brand.company_name || '';
      if (elements.brandSubtitleInput) elements.brandSubtitleInput.value = brand.subtitle || '';
      if (elements.brandWatermarkInput) elements.brandWatermarkInput.value = brand.is_customized ? (brand.watermark_text || '') : '';
    }
    if (elements.brandLogoFilename && !pendingLogoSourcePath) {
      elements.brandLogoFilename.textContent = brand.has_custom_logo ? t('في شعار محفوظ') : t('ما في شعار محفوظ');
    }
  }

  function applyPrivacyHeaderBadge(privacy) {
    if (!elements.btnHeaderPrivacy || !privacy) return;
    elements.btnHeaderPrivacy.classList.toggle('privacy-locked', Boolean(privacy.locked));
    const label = privacy.locked ? t('التكلفة والأرباح مقفولة') : t('قفل التكلفة والأرباح');
    elements.btnHeaderPrivacy.title = label;
    elements.btnHeaderPrivacy.querySelector('span').textContent = label;
  }

  function renderPeriodComparison(comp, curr = '') {
    const strip = document.getElementById('period-comparison-strip');
    if (!strip) return;
    strip.classList.toggle('hidden', !comp || !comp.has_comparison);
    if (!comp || !comp.has_comparison) return;
    if (comp.unit) curr = t(comp.unit);
    [['weekly', comp.weekly], ['monthly', comp.monthly]].forEach(([key, data]) => {
      if (!data) return;
      document.getElementById(`comp-${key}-val`).textContent = `${formatNumber(data.current)} ${curr}`.trim();
      const deltaEl = document.getElementById(`comp-${key}-delta`);
      const delta = data.delta_pct;
      const known = delta !== null && delta !== undefined;
      deltaEl.textContent = !known ? '' : delta === 0 ? t('نفس الفترة اللي قبلها')
        : t(delta > 0 ? 'زادت {n}%' : 'نزلت {n}%', { n: Math.abs(delta) });
      deltaEl.className = `period-delta-badge ${known && delta !== 0 ? (delta > 0 ? 'up' : 'down') : ''}`;
      document.getElementById(`comp-${key}-sub`).textContent = t(comp.has_invoices === false ? 'الفترة اللي قبلها {previous}' : 'الفترة اللي قبلها {previous}، وعدد الفواتير {now} مقابل {before}', {
        previous: `${formatNumber(data.previous)} ${curr}`.trim(), now: formatNumber(data.current_tx), before: formatNumber(data.previous_tx)
      });
    });
  }

  async function loadCommercialState() {
    if (!pyApi) return;
    try {
      if (pyApi.get_branding) {
        applyBrandingState(await pyApi.get_branding());
      }
      if (pyApi.get_license_status) {
        const lic = await pyApi.get_license_status();
        if (elements.licenseHwidCode) elements.licenseHwidCode.textContent = lic.hwid || '----';
        if (elements.licenseStatusBadge) {
          elements.licenseStatusBadge.textContent = lic.label || '';
          document.getElementById('license-tab').classList.toggle('hidden', lic.status === 'open');
        }
        if (elements.licenseCustomerInput && lic.customer_name) {
          elements.licenseCustomerInput.value = lic.customer_name;
        }
      }
      if (pyApi.get_privacy_status) {
        applyPrivacyHeaderBadge(await pyApi.get_privacy_status());
      }
      if (pyApi.get_smart_audit && elements.badgeAuditCount) {
        const audit = await pyApi.get_smart_audit();
        showAuditCount(audit?.summary?.total_alerts || 0);
      }
    } catch (e) {
      console.warn('Error loading commercial state:', e);
    }
  }

  async function openAuditDialog() {
    if (!elements.auditRadarDialog || !pyApi || !pyApi.get_smart_audit) return;
    await refreshAuditDialogContent();
    openModalDialogWithFallback(elements.auditRadarDialog);
  }

  async function refreshAuditDialogContent() {
    if (!pyApi || !pyApi.get_smart_audit) return;
    try {
      const audit = await pyApi.get_smart_audit();
      const s = audit.summary || {};
      const curr = audit.currency_symbol || currentCurrencySymbol || '';
      showAuditCount(s.total_alerts || 0);
      const frozen = s.frozen_capital_display || `${formatNumber(s.frozen_capital)} ${curr}`.trim();
      elements.auditSummaryPills.innerHTML = [
        ['كل الملاحظات', s.total_alerts || 0], ['خطيرة', s.critical || 0], ['تحذير', s.warning || 0], ['فلوس واقفة ببضاعة ما بتنباع', frozen]
      ].map(([label, value]) => `<span>${escapeHtml(t(label))}: <strong><bdi>${escapeHtml(value)}</bdi></strong></span>`).join('');

      const alerts = audit.alerts || [];
      elements.tbodyAuditAlerts.innerHTML = alerts.length ? '' : `<tr><td colspan="4" class="cell-empty">${escapeHtml(t('ما في ملاحظات: ما لقينا تسعير خاسر ولا بضاعة واقفة.'))}</td></tr>`;
      alerts.forEach(al => {
        const tr = document.createElement('tr');
        const cls = { critical: 'tag-out', warning: 'tag-soon' }[al.severity] || '';
        tr.innerHTML = `
          <td><span class="tag ${cls}">${escapeHtml(plain(al.badge) || t('تنبيه'))}</span></td>
          <td class="cell-strong"><bdi>${escapeHtml(al.title || '')}</bdi></td>
          <td>${escapeHtml(al.detail || '')}</td>
          <td><button type="button" class="btn btn-audit-ask">${escapeHtml(t('شوف التحليل'))}</button></td>`;
        tr.querySelector('.btn-audit-ask').addEventListener('click', () => {
          elements.auditRadarDialog.close('action');
          switchTab('tab-chat');
          elements.chatInput.value = al.suggested_question || al.title || '';
          handleSendMessage();
        });
        elements.tbodyAuditAlerts.appendChild(tr);
      });
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  function showAuditCount(count) {
    if (!elements.badgeAuditCount) return;
    elements.badgeAuditCount.textContent = String(count);
    elements.badgeAuditCount.classList.toggle('hidden', count === 0);
  }

  async function openPrivacyDialog() {
    if (!elements.privacyPinDialog || !pyApi || !pyApi.get_privacy_status) return;
    const st = await pyApi.get_privacy_status();
    applyPrivacyHeaderBadge(st);
    elements.privacyStatusDesc.textContent = st.label;
    elements.inputPinUnlock.value = '';
    elements.inputPinNew.value = '';
    elements.privacyUnlockGroup.classList.toggle('hidden', !st.locked);
    elements.privacySetupGroup.classList.toggle('hidden', st.locked);
    elements.btnPinLockNow.classList.toggle('hidden', st.locked || !st.enabled);
    elements.btnPinDisable.classList.toggle('hidden', st.locked || !st.enabled);
    document.getElementById('btn-privacy-submit').textContent = st.locked ? t('فتح القفل') : t('حفظ الرمز');
    openModalDialogWithFallback(elements.privacyPinDialog);
  }

  async function refreshViewsAfterPrivacyChange() {
    await loadCommercialState();
    await loadKpis();
    // أرقام معروضة من قبل القفل لا تبقى على الشاشة
    if (elements.aiCustomChartContainer) elements.aiCustomChartContainer.classList.add('hidden');
    if (activeSessionId) await renderSessionMessages(activeSessionId);
    await loadLowStockData();
    if (elements.selectExplorerTable && elements.selectExplorerTable.value) {
      await loadTableData(elements.selectExplorerTable.value, currentExplorerData.offset || 0);
    }
  }

  async function handleExportExecutiveBrief() {
    if (!pyApi || !pyApi.export_executive_brief_pdf) return;
    showToast(t('بجهّز التقرير...'), 'info');
    try {
      const res = await pyApi.export_executive_brief_pdf();
      if (res && res.success) {
        showToast(res.message, 'success');
      } else {
        showToast(res?.error || t('ما قدرت أصدّر الملف.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  async function handleExportPo(fmt) {
    if (!pyApi) return;
    const days = Number(elements.poCoverageDays ? elements.poCoverageDays.value : 14) || 14;
    const fn = fmt === 'pdf' ? pyApi.export_reorder_po_pdf : pyApi.export_reorder_po_excel;
    if (!fn) return;
    try {
      const res = await fn(days);
      if (res && res.success) {
        showToast(res.message, res.nothing ? 'info' : 'success');
      } else {
        showToast(res?.error || t('ما قدرت أصدّر الملف.'), 'error');
      }
    } catch (e) {
      showToast(t('صار خطأ: {error}', { error: e }), 'error');
    }
  }

  function setupCommercialEventListeners() {
    document.querySelectorAll('.pos-preset-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const key = btn.getAttribute('data-preset');
        const p = POS_PRESETS[key];
        if (!p) return;
        const elType = document.getElementById('wizard-sql-type');
        const elPort = document.getElementById('wizard-sql-port');
        const elHost = document.getElementById('wizard-sql-host');
        const elDb = document.getElementById('wizard-sql-db');
        const guideEl = document.getElementById('pos-preset-guide');
        if (elType) elType.value = p.engine;
        if (elPort) elPort.value = p.port;
        if (elHost) elHost.value = p.host;
        if (elDb) elDb.value = p.db;
        if (guideEl) guideEl.textContent = t(p.guide);
      });
    });

    if (elements.btnPickBrandLogo) {
      elements.btnPickBrandLogo.addEventListener('click', async () => {
        if (!pyApi || !pyApi.pick_brand_logo) return;
        const res = await pyApi.pick_brand_logo();
        if (res && res.success && res.path) {
          pendingLogoSourcePath = res.path;
          clearBrandLogoPending = false;
          if (elements.brandLogoFilename) elements.brandLogoFilename.textContent = t('الشعار الجديد: {name}. اضغط حفظ.', { name: res.filename || res.path });
        }
      });
    }

    if (elements.btnSaveBranding) {
      elements.btnSaveBranding.addEventListener('click', async () => {
        if (!pyApi || !pyApi.save_branding) return;
        const res = await pyApi.save_branding(
          elements.brandCompanyInput ? elements.brandCompanyInput.value : '',
          elements.brandSubtitleInput ? elements.brandSubtitleInput.value : '',
          pendingLogoSourcePath || '',
          elements.brandWatermarkInput ? elements.brandWatermarkInput.value : '',
          clearBrandLogoPending
        );
        if (res && res.success) {
          pendingLogoSourcePath = '';
          clearBrandLogoPending = false;
          applyBrandingState(res);
          await loadKpis();
          showToast(res.message, 'success');
        } else {
          showToast(res?.error || t('ما قدرت أحفظ الاسم والشعار.'), 'error');
        }
      });
    }

    if (elements.btnResetBranding) {
      elements.btnResetBranding.addEventListener('click', async () => {
        if (!pyApi || !pyApi.reset_branding) return;
        const res = await pyApi.reset_branding();
        pendingLogoSourcePath = '';
        clearBrandLogoPending = false;
        applyBrandingState(res);
        await loadKpis();
        showToast(t('رجع الاسم والشعار الأصلي.'), 'success');
      });
    }

    if (elements.btnCopyHwid) {
      elements.btnCopyHwid.addEventListener('click', async () => {
        const hwid = (elements.licenseHwidCode ? elements.licenseHwidCode.textContent : '').trim();
        if (!hwid) return;
        try {
          await navigator.clipboard.writeText(hwid);
          showToast(t('انتسخ رقم الجهاز.'), 'success');
        } catch (_) {
          showToast(t('رقم هذا الجهاز: {id}', { id: hwid }), 'info');
        }
      });
    }

    if (elements.btnActivateLicense) {
      elements.btnActivateLicense.addEventListener('click', async () => {
        if (!pyApi || !pyApi.activate_license) return;
        const key = elements.licenseKeyInput ? elements.licenseKeyInput.value.trim() : '';
        const cust = elements.licenseCustomerInput ? elements.licenseCustomerInput.value.trim() : '';
        const res = await pyApi.activate_license(key, cust);
        if (res && res.success) {
          await loadCommercialState();
          showToast(res.message, 'success');
        } else {
          showToast(res?.error || t('المفتاح مش صحيح.'), 'error');
        }
      });
    }

    if (elements.btnRefreshAudit) {
      elements.btnRefreshAudit.addEventListener('click', refreshAuditDialogContent);
    }
    if (elements.btnCloseAudit && elements.auditRadarDialog) {
      elements.btnCloseAudit.addEventListener('click', () => elements.auditRadarDialog.close('close'));
    }

    if (elements.btnPrivacyCancel && elements.privacyPinDialog) {
      elements.btnPrivacyCancel.addEventListener('click', () => elements.privacyPinDialog.close('cancel'));
    }
    if (elements.btnPinLockNow) {
      elements.btnPinLockNow.addEventListener('click', async () => {
        if (!pyApi || !pyApi.lock_privacy_pin) return;
        const res = await pyApi.lock_privacy_pin();
        elements.privacyPinDialog.close('lock');
        await refreshViewsAfterPrivacyChange();
        showToast(res?.message, 'info');
      });
    }
    if (elements.btnPinDisable) {
      elements.btnPinDisable.addEventListener('click', async () => {
        if (!pyApi || !pyApi.disable_privacy_pin) return;
        const pin = (elements.inputPinNew ? elements.inputPinNew.value : '') || (elements.inputPinUnlock ? elements.inputPinUnlock.value : '');
        const res = await pyApi.disable_privacy_pin(pin);
        if (res && res.success) {
          elements.privacyPinDialog.close('disable');
          await refreshViewsAfterPrivacyChange();
          showToast(res.message, 'success');
        } else {
          showToast(res?.error || t('اكتب رمز المدير أول.'), 'error');
        }
      });
    }
    if (elements.privacyPinForm) {
      elements.privacyPinForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!pyApi) return;
        const st = await pyApi.get_privacy_status();
        let res = null;
        if (st.locked) {
          const pin = elements.inputPinUnlock ? elements.inputPinUnlock.value : '';
          res = await pyApi.unlock_privacy_pin(pin);
        } else {
          const newPin = elements.inputPinNew ? elements.inputPinNew.value : '';
          res = await pyApi.setup_privacy_pin(newPin, '');
        }
        if (res && res.success) {
          elements.privacyPinDialog.close('done');
          await refreshViewsAfterPrivacyChange();
          showToast(res.message, 'success');
        } else {
          showToast(res?.error || t('الرمز مش صحيح.'), 'error');
        }
      });
    }
  }

  // Utilities
  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function icon(id) {
    return `<svg aria-hidden="true"><use href="#${id}"></use></svg>`;
  }

  // الرموز التعبيرية بنصوص المحرك بدلها أيقونات بالتصميم
  function plain(text) {
    return String(text ?? '').replace(/(?![©®™])\p{Extended_Pictographic}️?[ \t]*/gu, '').trim();
  }

  // ==========================================
  // Language and theme
  // ==========================================
  function saveUiSettings(changes) {
    if (pyApi && pyApi.save_ui_settings) pyApi.save_ui_settings(changes).catch(e => console.warn('UI settings not saved:', e));
  }

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('store_ai_theme', theme); } catch (_) {}
    if (activeTab === 'tab-charts') loadChartsData();
    if (charts.custom && lastCustomChart) renderCustomChart(lastCustomChart);
  }

  async function changeLanguage(lang) {
    if (lang === I18N.lang) return;
    I18N.set(lang);
    if (pyApi && pyApi.save_ui_settings) await pyApi.save_ui_settings({ language: lang });  // الأرقام والتنبيهات بتيجي من البرنامج باللغة الجديدة
    elements.aiCustomChartContainer.classList.add('hidden');
    await refreshAllData();
    if (activeTab !== 'tab-chat') switchTab(activeTab);
    if (pyApi && pyApi.get_data_state) renderSyncState(await pyApi.get_data_state());
    if (!elements.importReport.classList.contains('hidden')) await loadImportReport();
  }

  function setupPreferences() {
    document.querySelectorAll('.lang-btn').forEach(btn => btn.addEventListener('click', () => changeLanguage(btn.dataset.lang)));
    document.getElementById('btn-theme').addEventListener('click', () => {
      const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      applyTheme(theme);
      saveUiSettings({ theme });
    });
    document.querySelectorAll('.settings-tab').forEach(btn => btn.addEventListener('click', () => openSettingsPane(btn.dataset.settings)));
  }

  function openSettingsPane(id) {
    document.querySelectorAll('.settings-tab').forEach(b => b.classList.toggle('active', b.dataset.settings === id));
    document.querySelectorAll('.settings-section').forEach(s => s.classList.toggle('active', s.id === id));
  }

  // نافذة البرنامج ما بتحفظ localStorage بعد الإغلاق، فالاختيارات محفوظة بملف عند البرنامج
  async function restorePreferences() {
    const saved = pyApi && pyApi.get_ui_settings ? await pyApi.get_ui_settings() : {};
    if (saved.theme) applyTheme(saved.theme);
    if (saved.shortcuts) localStorage.setItem(SHORTCUTS_STORAGE_KEY, JSON.stringify(saved.shortcuts));
    I18N.set(saved.language || 'ar');
  }

  // Bootstrap
  window.addEventListener('DOMContentLoaded', initApp);

})();
