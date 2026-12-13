/**
 * AI Store Manager - Modern Web UI Application Controller
 * Powered by PyWebView (Chromium WebView2) + Local Python AI Backend
 */

(function () {
  'use strict';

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
  let currentBranding = {
    watermark_text: 'AI Store Manager | مساعد المدير الذكي',
    is_customized: false,
    effective_title: 'لوحة إدارة المتجر الذكية',
    effective_subtitle: 'Store AI Executive Assistant'
  };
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
      guide: 'قالب SQLEXPRESS المحلي: مثالي لبرامج المحاسبة المحلية المثبتة على نفس الجهاز. اترك المستخدم وكلمة المرور فارغين لمصادقة Windows.'
    },
    lan_pos: {
      engine: 'sqlserver',
      host: '192.168.1.100\\SQLEXPRESS',
      port: 1433,
      db: 'POS_DB',
      guide: 'قالب شبكة نقاط البيع (LAN): استبدل عنوان الـ IP بعنوان سيرفر المحاسبة وتأكد من تفعيل TCP/IP وفتح المنفذ 1433.'
    },
    postgres: {
      engine: 'postgres',
      host: 'localhost',
      port: 5432,
      db: 'store_db',
      guide: 'قالب PostgreSQL: يدعم قواعد البيانات المحلية والسحابية عبر المنفذ الافتراضي 5432.'
    },
    mysql: {
      engine: 'mysql',
      host: 'localhost',
      port: 3306,
      db: 'pos_store',
      guide: 'قالب MySQL / MariaDB: مناسب لأنظمة المتاجر ونقاط البيع المبنية على MySQL عبر المنفذ 3306.'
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
    kpiRevenue: document.getElementById('kpi-total-revenue'),
    kpiInvoices: document.getElementById('kpi-total-invoices'),
    kpiStock: document.getElementById('kpi-total-stock'),
    kpiLowStock: document.getElementById('kpi-low-stock-count'),

    // Analyzing Overlay
    aiAnalyzingOverlay: document.getElementById('ai-analyzing-overlay'),
    analyzingTitle: document.getElementById('analyzing-title'),
    analyzingSub: document.getElementById('analyzing-sub'),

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
    btnHeaderHistory: document.getElementById('btn-header-history'),
    btnHeaderNewSession: document.getElementById('btn-header-new-session'),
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
    quickPills: document.querySelectorAll('.quick-pill'),

    // Settings Modal & Diagnostics
    modalAiText: document.getElementById('modal-ai-text'),
    modalAiDot: document.getElementById('modal-ai-dot'),
    modalAiDesc: document.getElementById('modal-ai-desc'),
    btnModalTestAi: document.getElementById('btn-modal-test-ai'),
    btnModalClearMemory: document.getElementById('btn-modal-clear-memory'),
    modalSourceName: document.getElementById('modal-source-name'),
    modalActiveSourcePill: document.getElementById('modal-active-source-pill'),

    // Setup Wizard Modal
    wizardModal: document.getElementById('setup-wizard-modal'),
    wizardWelcomeBanner: document.getElementById('wizard-welcome-banner'),
    btnCloseWizard: document.getElementById('btn-close-wizard'),
    btnCancelWizard: document.getElementById('btn-cancel-wizard'),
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
    brandCustomBadge: document.getElementById('brand-custom-badge'),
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

    setupEventListeners();
    initShortcutsManager();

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

    await refreshAllData();
    watchDataChanges();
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
    const time = state.synced_at ? new Date(state.synced_at * 1000).toLocaleTimeString('ar-JO-u-nu-latn', { hour: '2-digit', minute: '2-digit' }) : '';
    elements.syncState.classList.toggle('sync-error', Boolean(state.error));
    elements.syncState.textContent = state.syncing ? 'بقرأ البيانات الجديدة...' : time ? `آخر تحديث ${time}` : '';
    elements.syncState.title = state.error || 'البرنامج بيتابع بياناتك وبيحدّث الأرقام لحاله';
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
        showAnalyzingOverlay('جاري إعادة فحص ومزامنة البيانات بالذكاء الاصطناعي...', 'تحديث كافة المؤشرات وقراءة التغييرات الحية');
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
    if (elements.btnHeaderHistory) {
      elements.btnHeaderHistory.addEventListener('click', toggleHistoryDrawer);
    }
    if (elements.btnHeaderNewSession) {
      elements.btnHeaderNewSession.addEventListener('click', createNewSession);
    }

    // Chat Drawer Toggle
    elements.btnOpenHistory.addEventListener('click', toggleHistoryDrawer);
    elements.btnCloseDrawer.addEventListener('click', toggleHistoryDrawer);

    // New Session & Clear
    elements.btnNewSession.addEventListener('click', createNewSession);
    elements.btnClearAllSessions.addEventListener('click', clearAllSessions);

    // Modal AI Diagnostics & Memory Actions
    if (elements.btnModalTestAi) {
      elements.btnModalTestAi.addEventListener('click', async () => {
        if (!pyApi) return;
        elements.btnModalTestAi.textContent = 'جاري الفحص...';
        try {
          const res = await pyApi.test_ai_connection();
          if (res && res.success) {
            if (elements.modalAiText) {
              elements.modalAiText.textContent = res.text;
              elements.modalAiText.style.color = res.color || 'var(--apple-green)';
            }
            if (elements.modalAiDot && res.color) {
              elements.modalAiDot.style.background = res.color;
            }
            showToast(`✅ ${res.message}`, 'success');
          } else {
            showToast(`⚠️ تنبيه: ${res?.error || 'تعذر فحص المحرك'}`, 'warning');
          }
        } catch (err) {
          showToast(`❌ خطأ أثناء الفحص: ${err}`, 'error');
        } finally {
          elements.btnModalTestAi.innerHTML = `<svg width="13" height="13"><use href="#icon-refresh"></use></svg> إعادة فحص استجابة الموديل`;
        }
      });
    }

    if (elements.btnModalClearMemory) {
      elements.btnModalClearMemory.addEventListener('click', async () => {
        await createNewSession();
        showToast('✅ تم مسح ذاكرة المحادثة وبدء جلسة عمل جديدة بنجاح.', 'success');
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

    // Quick Suggestions
    elements.quickPills.forEach(pill => {
      pill.addEventListener('click', () => {
        const prompt = pill.getAttribute('data-prompt');
        if (prompt) {
          switchTab('tab-chat');
          elements.chatInput.value = prompt;
          handleSendMessage();
        }
      });
    });

    // Charts Refresh & Export
    if (elements.btnRefreshCharts) elements.btnRefreshCharts.addEventListener('click', loadChartsData);
    if (elements.btnExportTrendChart) {
      elements.btnExportTrendChart.addEventListener('click', async () => {
        await exportChartToImage(elements.canvasTrend, 'مسار_المبيعات_والإيرادات_الدورية');
      });
    }
    if (elements.btnExportTopChart) {
      elements.btnExportTopChart.addEventListener('click', async () => {
        await exportChartToImage(elements.canvasTop, 'الأصناف_الأكثر_طلبا_ومبيعا');
      });
    }
    if (elements.btnExportCategoriesChart) {
      elements.btnExportCategoriesChart.addEventListener('click', async () => {
        await exportChartToImage(elements.canvasCategories, 'توزيع_الإيرادات_حسب_الأقسام');
      });
    }
    if (elements.btnExportAiChart) {
      elements.btnExportAiChart.addEventListener('click', async () => {
        const title = (elements.aiCustomChartTitle ? elements.aiCustomChartTitle.textContent : '').trim() || 'الرسم_المخصص_بالذكاء_الاصطناعي';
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
    if (elements.btnCancelWizard) elements.btnCancelWizard.addEventListener('click', closeSetupWizard);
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
          if (elements.wizardFilePath) {
            if (stype === 'excel') elements.wizardFilePath.placeholder = 'اختر ملف Excel بصيغة (.xlsx أو .xls)...';
            else if (stype === 'sqlite') elements.wizardFilePath.placeholder = 'اختر قاعدة بيانات SQLite بصيغة (.db أو .sqlite)...';
            else if (stype === 'csv') elements.wizardFilePath.placeholder = 'اختر ملف بيانات CSV بصيغة (.csv)...';
          }
        }
      });
    });

    elements.btnWizardBrowse.addEventListener('click', handleBrowseFile);
  }

  // ==========================================
  // Navigation & Tabs
  // ==========================================
  function switchTab(tabId) {
    activeTab = tabId;
    elements.tabButtons.forEach(btn => {
      if (btn.getAttribute('data-tab') === tabId) {
        btn.classList.add('active');
      } else {
        btn.classList.remove('active');
      }
    });

    elements.viewPanes.forEach(pane => {
      if (pane.id === tabId) {
        pane.classList.add('active');
      } else {
        pane.classList.remove('active');
      }
    });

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

  function showToast(message, type = 'info', durationMs = 5000) {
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
    closeBtn.setAttribute('aria-label', 'إغلاق الإشعار');
    closeBtn.textContent = '×';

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

  function showConfirmModal(title, message, confirmLabel = 'تأكيد', isDanger = false) {
    const dlg = elements.confirmDialog;
    if (!dlg || typeof dlg.showModal !== 'function') {
      return Promise.resolve(false);
    }
    const opener = document.activeElement;
    if (elements.confirmDialogTitle) elements.confirmDialogTitle.textContent = title || 'تأكيد الإجراء';
    if (elements.confirmDialogMessage) elements.confirmDialogMessage.textContent = message || '';
    if (elements.btnConfirmOk) {
      elements.btnConfirmOk.textContent = confirmLabel || 'تأكيد';
      elements.btnConfirmOk.className = isDanger ? 'btn-sidebar-danger btn-secondary-glass' : 'btn-primary-glass';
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
    if (title && elements.analyzingTitle) elements.analyzingTitle.textContent = title;
    if (sub && elements.analyzingSub) elements.analyzingSub.textContent = sub;
    elements.aiAnalyzingOverlay.classList.remove('hidden');
  }

  function hideAnalyzingOverlay() {
    if (!elements.aiAnalyzingOverlay) return;
    elements.aiAnalyzingOverlay.classList.add('hidden');
  }

  function renderQuickSuggestions(questions) {
    if (!elements.chatQuickSuggestions || !questions || !questions.length) return;
    elements.chatQuickSuggestions.innerHTML = '';
    questions.forEach((q) => {
      const btn = document.createElement('button');
      btn.className = 'quick-pill';
      btn.dataset.prompt = q;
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

      // 1. تحديث اسم النظام ومجاله المكتشف بالذكاء الاصطناعي (أو هوية العميل المخصصة)
      const hasCustomTitle = Boolean(kpis.branding && kpis.branding.company_name);
      if (elements.brandSystemTitle) {
        elements.brandSystemTitle.textContent = hasCustomTitle
          ? kpis.branding.effective_title
          : (kpis.system_title || 'لوحة إدارة المتجر الذكية');
      }
      if (elements.brandSystemSubtitle) {
        const hasCustomSub = Boolean(kpis.branding && kpis.branding.subtitle);
        elements.brandSystemSubtitle.textContent = hasCustomSub
          ? kpis.branding.effective_subtitle
          : (kpis.system_subtitle || 'Store AI Executive Assistant');
      }

      // 2. تحديث قائمة الأسئلة الاستفسارية المقترحة تلقائياً
      if (kpis.suggested_questions && kpis.suggested_questions.length) {
        renderQuickSuggestions(kpis.suggested_questions);
      }

      // 3. بناء وتحديث بطاقات الـ KPIs الأربعة بديناميكية تامة
      if (kpis.cards && kpis.cards.length === 4 && elements.kpiHeaderBar) {
        const colorClasses = ['kpi-revenue', 'kpi-invoices', 'kpi-stock', 'kpi-low-stock'];
        elements.kpiHeaderBar.innerHTML = '';
        kpis.cards.forEach((card, idx) => {
          const cardDiv = document.createElement('div');
          cardDiv.className = `kpi-card ${colorClasses[idx] || 'kpi-revenue'}`;
          const iconId = card.icon || 'icon-stock';
          cardDiv.innerHTML = `
            <div class="kpi-content">
              <span class="kpi-title" title="${escapeHtml(card.title)}">
                <svg width="14" height="14"><use href="#${iconId}"></use></svg>
                ${escapeHtml(card.title)}
              </span>
              <span class="kpi-value">${escapeHtml(card.formatted_value || '0')}</span>
            </div>
            <div class="kpi-icon-pill">
              <svg width="18" height="18"><use href="#${iconId}"></use></svg>
            </div>
          `;
          elements.kpiHeaderBar.appendChild(cardDiv);
        });
      } else {
        if (elements.kpiRevenue) elements.kpiRevenue.textContent = kpis.total_revenue || '0.00';
        if (elements.kpiInvoices) elements.kpiInvoices.textContent = kpis.total_invoices || '0 حركة';
        if (elements.kpiStock) elements.kpiStock.textContent = kpis.total_stock || '0 قطعة';
        if (elements.kpiLowStock) elements.kpiLowStock.textContent = kpis.low_stock_count || '0 صنف';
      }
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
      if (elements.sidebarSourceName) elements.sidebarSourceName.textContent = labelText;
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
      const status = await pyApi.get_ai_status();
      if (elements.modalAiText) {
        elements.modalAiText.textContent = status.text;
        elements.modalAiText.style.color = status.color || 'var(--apple-green)';
      }
      if (elements.modalAiDot && status.color) {
        elements.modalAiDot.style.background = status.color;
      }
      if (elements.sidebarAiText) elements.sidebarAiText.textContent = status.text;
      if (elements.dotAiStatus && status.color) {
        elements.dotAiStatus.style.background = status.color;
      }
    } catch (e) {
      console.error('Error loading AI status:', e);
    }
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
      appendErrorBubble(`حدث خطأ أثناء معالجة السؤال: ${e}`);
    } finally {
      elements.btnSendChat.disabled = false;
      elements.chatInput.focus();
    }
  }

  function appendUserBubble(text) {
    const div = document.createElement('div');
    div.className = 'chat-msg-user';
    const timeStr = new Date().toLocaleTimeString('ar-EG', { hour: '2-digit', minute: '2-digit' });
    div.innerHTML = `
      <div>${escapeHtml(text)}</div>
      <div class="bubble-time">${timeStr}</div>
    `;
    elements.chatMessages.appendChild(div);
    scrollToBottom();
  }

  function appendLoadingBubble(id) {
    const div = document.createElement('div');
    div.id = id;
    div.className = 'chat-msg-ai';
    div.innerHTML = `
      <div style="display: flex; align-items: center; gap: 10px; color: var(--apple-cyan);">
        <span class="dot-indicator" style="background: var(--apple-cyan); animation: pulseDot 1s infinite;"></span>
        <span>جاري تحليل استفسار المدير العام واستعلام مركز البيانات...</span>
      </div>
    `;
    elements.chatMessages.appendChild(div);
    scrollToBottom();
  }

  function appendErrorBubble(errText) {
    const div = document.createElement('div');
    div.className = 'chat-msg-ai';
    div.style.borderColor = 'rgba(255, 69, 58, 0.4)';
    div.innerHTML = `
      <div style="color: var(--apple-red); font-weight: 600;">⚠️ تنبيه</div>
      <div style="color: var(--text-primary); font-size: 13px;">${escapeHtml(errText)}</div>
    `;
    elements.chatMessages.appendChild(div);
    scrollToBottom();
  }

  function appendAiReportCard(report) {
    const div = document.createElement('div');
    div.className = 'chat-msg-ai';

    // 1. Header
    let html = `
      <div class="report-header">
        <div class="report-title-box">
          <span class="report-title">${escapeHtml(report.title || 'تقرير استعلام مباشر')}</span>
          <span class="report-badge">${escapeHtml(report.source_label || 'من بياناتك')}</span>
        </div>
        <button type="button" class="btn-export-pdf" title="تصدير التقرير بصيغة PDF عربية احترافية">
          📄 تصدير PDF
        </button>
      </div>
    `;

    // 2. Adaptive Rendering based on format_type
    if (report.format_type === 'direct_kpi' && report.direct_kpi) {
      const dk = report.direct_kpi;
      html += `
        <div class="card-direct-answer">
          <div class="direct-answer-header">
            <span class="direct-kpi-badge">✨ ${escapeHtml(dk.badge_text || 'النتيجة المباشرة')}</span>
            <span style="font-size: 11.5px; color: var(--text-muted);">${escapeHtml(report.source_label || 'استعلام مباشر')}</span>
          </div>
          <div class="direct-main-box">
            <div class="direct-kpi-val">${escapeHtml(dk.main_value)}</div>
            <div class="direct-kpi-lbl">${escapeHtml(dk.main_label)}</div>
          </div>
      `;
      if (dk.meta_items && dk.meta_items.length > 0) {
        html += `<div class="direct-meta-grid">`;
        dk.meta_items.forEach(item => {
          html += `
            <div class="direct-meta-item">
              <div class="direct-meta-lbl">${escapeHtml(item.label)}</div>
              <div class="direct-meta-val">${escapeHtml(item.value)}</div>
            </div>
          `;
        });
        html += `</div>`;
      }
      if (dk.summary) {
        html += `<div class="direct-summary-box">💡 ${escapeHtml(dk.summary)}</div>`;
      }
      html += `</div>`;

    } else if (report.format_type === 'comparison' && report.comparison_info) {
      const ci = report.comparison_info;
      html += `
        <div class="card-comparison">
          <div class="direct-answer-header">
            <span class="direct-kpi-badge" style="color: #a7f3d0; border-color: rgba(52,211,153,0.35); background: rgba(52,211,153,0.15);">⚖️ مقارنة أداء مباشرة</span>
            <span style="font-size: 11.5px; color: var(--text-muted);">${escapeHtml(report.source_label || 'مقارنة')}</span>
          </div>
          <div class="comparison-grid">
      `;
      ci.entities.forEach(e => {
        html += `
          <div class="comparison-tile">
            <div class="comparison-name">${escapeHtml(e.name)}</div>
            <div class="comparison-val">${escapeHtml(e.value)}</div>
            <div class="comparison-lbl">${escapeHtml(e.metric_label)}</div>
        `;
        if (e.details && e.details.length > 0) {
          html += `<div class="comparison-details">`;
          e.details.forEach(d => {
            html += `<div>${escapeHtml(d.label)}: <strong>${escapeHtml(d.value)}</strong></div>`;
          });
          html += `</div>`;
        }
        html += `</div>`;
      });
      html += `</div>`;
      if (ci.verdict) {
        html += `<div class="comparison-verdict">🎯 ${escapeHtml(ci.verdict)}</div>`;
      }
      html += `</div>`;

    } else if (report.format_type === 'advisory' && report.advisory_info) {
      const adv = report.advisory_info;
      html += `
        <div class="card-advisory">
          <div class="direct-answer-header">
            <span class="direct-kpi-badge" style="color: #fbbf24; border-color: rgba(251,191,36,0.35); background: rgba(251,191,36,0.15);">${escapeHtml(adv.badge || '💼 استشارة وتوصيات إدارية')}</span>
          </div>
          <div class="direct-summary-box" style="border-right-color: #fbbf24; margin-bottom: 12px;">
            ${escapeHtml(adv.summary)}
          </div>
          <div class="advisory-actions-list">
      `;
      adv.actions.forEach(act => {
        html += `
          <div class="advisory-action-item ${act.type || 'action'}">
            <div>
              <div class="advisory-item-title">${escapeHtml(act.title)}</div>
              <div class="advisory-item-text">${escapeHtml(act.text)}</div>
            </div>
          </div>
        `;
      });
      html += `</div></div>`;

    } else {
      // Traditional Full Report / Metrics
      if (report.metrics && report.metrics.length > 0) {
        html += `<div class="report-kpi-grid">`;
        report.metrics.forEach(m => {
          html += `
            <div class="rep-kpi-box">
              <div class="rep-kpi-lbl">${escapeHtml(m.label)}</div>
              <div class="rep-kpi-val" style="color: ${m.color || '#fff'}">${escapeHtml(m.value)}</div>
            </div>
          `;
        });
        html += `</div>`;
      }

      if (report.deep_analysis) {
        html += `
          <div class="report-analysis-box">
            <div class="analysis-header">
              💡 الخلاصة
            </div>
            <div class="analysis-text">${escapeHtml(report.deep_analysis)}</div>
          </div>
        `;
      }

      if (report.recommendations && report.recommendations.length > 0) {
        html += `
          <div class="report-recommendations">
            <div class="rec-title">⚡ ملاحظات:</div>
            <ul class="rec-list">
        `;
        report.recommendations.forEach(r => {
          html += `<li class="rec-item">${escapeHtml(r)}</li>`;
        });
        html += `</ul></div>`;
      }
    }

    // 5. Data Table Section (For table_list or full_report, or when rows exist and not direct_kpi with 1 row)
    if (report.format_type !== 'direct_kpi' && report.table_headers && report.table_headers.length > 0 && report.table_rows && report.table_rows.length > 0) {
      const tableId = 'report-table-' + Date.now();
      html += `
        <div class="report-table-section">
          <div class="table-toolbar">
            <span class="table-count-label">إجمالي السجلات: ${report.table_rows.length} سجل</span>
            <button class="btn-export-excel" data-title="${escapeHtml(report.title || 'تقرير')}" data-table-id="${tableId}">
              <svg width="14" height="14"><use href="#icon-excel"></use></svg>
              تصدير التقرير إلى Excel
            </button>
          </div>
          <div class="table-responsive-box" role="region" aria-label="جدول نتائج التقرير" tabindex="0">
            <table class="modern-table" id="${tableId}">
              <thead>
                <tr>
      `;
      report.table_headers.forEach(h => {
        html += `<th>${escapeHtml(h)}</th>`;
      });
      html += `</tr></thead><tbody>`;

      report.table_rows.forEach(row => {
        html += `<tr>`;
        row.forEach(val => {
          html += `<td>${escapeHtml(val)}</td>`;
        });
        html += `</tr>`;
      });

      html += `</tbody></table></div></div>`;
    }

    // 6. Collapsible SQL Inspector Accordion
    if (report.sql_query || report.sql) {
      const sqlText = report.sql_query || report.sql;
      html += `
        <div class="sql-accordion">
          <div class="sql-acc-header" onclick="this.parentElement.classList.toggle('open')">
            <span>🔍 كشف استعلام SQL والعمليات الفنية المباشرة</span>
            <span style="font-size: 10px; opacity: 0.7;">انقر للإظهار / الإخفاء ▼</span>
          </div>
          <div class="sql-code-box">${escapeHtml(sqlText)}</div>
        </div>
      `;
    }

    // 7. Dynamic AI Follow-up Questions (محرّك الأسئلة الذكية التفاعلية)
    if (report.suggested_questions && report.suggested_questions.length > 0) {
      html += `
        <div class="report-suggested-questions">
          <div class="suggested-q-title">
            ✨ أسئلة تكمّل هذا الجواب (انقر للسؤال فوراً):
          </div>
          <div class="suggested-q-chips">
      `;
      report.suggested_questions.forEach(q => {
        html += `<button class="dynamic-ai-chip" data-prompt="${escapeHtml(q)}">💡 ${escapeHtml(q)}</button>`;
      });
      html += `</div></div>`;
    }

    div.innerHTML = html;

    // Attach export listeners (Excel + PDF)
    const exportBtn = div.querySelector('.btn-export-excel');
    if (exportBtn) {
      exportBtn.addEventListener('click', () => {
        const title = exportBtn.getAttribute('data-title');
        exportReportToExcel(title, report.table_headers, report.table_rows);
      });
    }
    const exportPdfBtn = div.querySelector('.btn-export-pdf');
    if (exportPdfBtn) {
      exportPdfBtn.addEventListener('click', () => {
        const title = report.title || 'تقرير استعلام مباشر';
        const pdfSummary = report.deep_analysis
          || (report.direct_kpi && report.direct_kpi.summary)
          || (report.advisory_info && report.advisory_info.summary)
          || (report.comparison_info && report.comparison_info.verdict)
          || '';
        let pdfHeaders = report.table_headers || [];
        let pdfRows = report.table_rows || [];
        if ((!pdfHeaders.length || !pdfRows.length) && report.direct_kpi) {
          pdfHeaders = ['المؤشر', 'القيمة'];
          pdfRows = [[report.direct_kpi.main_label || 'النتيجة', report.direct_kpi.main_value || '']];
          if (report.direct_kpi.meta_items) {
            report.direct_kpi.meta_items.forEach(item => pdfRows.push([item.label, item.value]));
          }
        }
        exportReportToPdf(title, pdfHeaders, pdfRows, pdfSummary);
      });
    }

    // Attach suggested question chips listeners
    div.querySelectorAll('.dynamic-ai-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        const prompt = chip.getAttribute('data-prompt');
        if (prompt) {
          switchTab('tab-chat');
          elements.chatInput.value = prompt;
          handleSendMessage();
        }
      });
    });

    elements.chatMessages.appendChild(div);
    scrollToBottom();

    // Update bottom suggestions bar dynamically
    if (report.suggested_questions && report.suggested_questions.length > 0) {
      updateDynamicQuickSuggestions(report.suggested_questions);
    }
  }

  function updateDynamicQuickSuggestions(questions) {
    if (!questions || !questions.length) return;
    const container = document.getElementById('chat-quick-suggestions');
    if (!container) return;
    container.innerHTML = '';
    questions.forEach(q => {
      const btn = document.createElement('button');
      btn.className = 'quick-pill dynamic-ai-pill';
      btn.setAttribute('data-prompt', q);
      btn.innerHTML = `✨ ${escapeHtml(q)}`;
      btn.addEventListener('click', () => {
        switchTab('tab-chat');
        elements.chatInput.value = q;
        handleSendMessage();
      });
      container.appendChild(btn);
    });
  }

  function scrollToBottom() {
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
  }

  function removeElementById(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
  }

  // ==========================================
  // Sessions Management
  // ==========================================
  async function loadSessions(shouldRenderActive = false) {
    if (!pyApi) return;
    try {
      sessions = await pyApi.get_sessions();
      renderHistoryList(sessions);

      if (shouldRenderActive && sessions.length > 0) {
        const active = sessions.find(s => s.is_active) || sessions[0];
        activeSessionId = active.id;
        elements.labelActiveSession.textContent = `الجلسة الحالية: ${active.title}`;
        await renderSessionMessages(activeSessionId);
      }
    } catch (e) {
      console.error('Error loading sessions:', e);
    }
  }

  function renderHistoryList(sessionsList) {
    elements.historyList.innerHTML = '';
    if (!sessionsList || sessionsList.length === 0) {
      elements.historyList.innerHTML = `<div style="text-align: center; color: var(--text-muted); padding: 20px;">لا توجد محادثات سابقة</div>`;
      return;
    }

    sessionsList.forEach(s => {
      const div = document.createElement('div');
      div.className = `history-item ${s.id === activeSessionId ? 'active' : ''}`;
      div.innerHTML = `
        <div class="history-info">
          <span class="hist-title">${escapeHtml(s.title || 'محادثة')}</span>
          <span class="hist-meta">${s.created_at || ''} (${s.message_count} رسائل)</span>
        </div>
        <button class="btn-del-session" data-id="${s.id}" title="حذف هذه المحادثة">
          <svg width="14" height="14"><use href="#icon-trash"></use></svg>
        </button>
      `;

      div.addEventListener('click', (e) => {
        if (e.target.closest('.btn-del-session')) {
          e.stopPropagation();
          deleteSession(s.id);
          return;
        }
        switchToSession(s.id, s.title);
      });

      elements.historyList.appendChild(div);
    });
  }

  async function switchToSession(sessionId, title) {
    if (!pyApi) return;
    activeSessionId = sessionId;
    if (title) elements.labelActiveSession.textContent = `الجلسة الحالية: ${title}`;
    toggleHistoryDrawer();
    await renderSessionMessages(sessionId);
    loadSessions(false);
  }

  async function renderSessionMessages(sessionId) {
    if (!pyApi) return;
    elements.chatMessages.innerHTML = '';
    try {
      const sess = await pyApi.switch_session(sessionId);
      if (sess && sess.title) {
        elements.labelActiveSession.textContent = `الجلسة الحالية: ${sess.title}`;
      }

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
    elements.chatMessages.innerHTML = `
      <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100%; text-align: center; gap: 12px; color: var(--text-secondary);">
        <svg width="48" height="48" style="color: var(--apple-blue); opacity: 0.8;"><use href="#icon-chat"></use></svg>
        <div style="font-size: 16px; font-weight: 700; color: #fff;">أهلاً بك في المساعد الذكي للبيانات</div>
        <div style="font-size: 13px; max-width: 440px; line-height: 1.6;">
          محرك الذكاء الاصطناعي المحلي جاهز للإجابة على استفساراتك وتحليل قاعدة البيانات وإنشاء التقارير والرسوم بدقة عالية.
        </div>
      </div>
    `;
  }

  async function createNewSession() {
    if (!pyApi) return;
    try {
      const sess = await pyApi.new_session();
      activeSessionId = sess.id;
      elements.labelActiveSession.textContent = `الجلسة الحالية: ${sess.title || 'محادثة جديدة'}`;
      renderEmptyChatState();
      if (isHistoryOpen) toggleHistoryDrawer();
      await loadSessions(false);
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
        renderHistoryList(sessions);
        if (activeSessionId === sessionId && res.active_session) {
          activeSessionId = res.active_session.id;
          elements.labelActiveSession.textContent = `الجلسة الحالية: ${res.active_session.title}`;
          await renderSessionMessages(activeSessionId);
        }
      }
    } catch (e) {
      console.error('Error deleting session:', e);
    }
  }

  async function clearAllSessions() {
    if (!pyApi) return;
    const confirmed = await showConfirmModal(
      'مسح سجل المحادثات',
      'هل أنت متأكد من مسح كافة سجلات المحادثات السابقة؟',
      'مسح الكل',
      true
    );
    if (!confirmed) return;
    try {
      const res = await pyApi.clear_all_sessions();
      if (res && res.active_session) {
        activeSessionId = res.active_session.id;
        elements.labelActiveSession.textContent = `الجلسة الحالية: ${res.active_session.title}`;
        renderEmptyChatState();
        renderHistoryList(res.sessions || []);
        showToast('✅ تم مسح كافة سجلات المحادثات بنجاح.', 'success');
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
      for (const [id, chart] of [['title-chart-trend', data.sales_trend], ['title-chart-top', data.top_products], ['title-chart-categories', data.categories]]) {
        const heading = document.getElementById(id);
        if (heading) {
          heading.dataset.store ??= heading.textContent;
          heading.textContent = (chart && chart.title) || heading.dataset.store;
        }
      }
      renderTrendChart(data.sales_trend);
      renderTopProductsChart(data.top_products);
      renderCategoriesChart(data.categories);
      await loadChartSuggestions();
      if (pyApi.get_period_comparison) {
        const comp = await pyApi.get_period_comparison();
        renderPeriodComparison(comp, currentCurrencySymbol);
      }
    } catch (e) {
      console.error('Error loading charts data:', e);
    }
  }

  function renderTrendChart(trend) {
    if (!elements.canvasTrend) return;
    if (charts.trend) charts.trend.destroy();

    const ctx = elements.canvasTrend.getContext('2d');
    charts.trend = new Chart(ctx, {
      type: 'line',
      data: {
        labels: trend.labels || [],
        datasets: [{
          label: trend.title || `المبيعات (${currentCurrencySymbol || ''})`,
          data: trend.data || [],
          borderColor: '#0A84FF',
          backgroundColor: 'rgba(10, 132, 255, 0.15)',
          fill: true,
          tension: 0.35,
          borderWidth: 2.5,
          pointBackgroundColor: '#0A84FF',
          pointRadius: 4
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false }
        },
        scales: {
          x: {
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: { color: '#9FA4B2', font: { family: 'inherit', size: 11 } }
          },
          y: {
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: { color: '#9FA4B2', font: { family: 'inherit', size: 11 } }
          }
        }
      }
    });
  }

  function renderTopProductsChart(top) {
    if (!elements.canvasTop) return;
    if (charts.top) charts.top.destroy();

    const ctx = elements.canvasTop.getContext('2d');
    charts.top = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: top.labels || [],
        datasets: [{
          label: top.title || 'القطع المباعة',
          data: top.data || [],
          backgroundColor: '#30D158',
          borderRadius: 6
        }]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: {
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: { color: '#9FA4B2', font: { size: 10 } }
          },
          y: {
            grid: { display: false },
            ticks: { color: '#F5F5F7', font: { size: 10 } }
          }
        }
      }
    });
  }

  function renderCategoriesChart(cats) {
    if (!elements.canvasCategories) return;
    if (charts.categories) charts.categories.destroy();

    const ctx = elements.canvasCategories.getContext('2d');
    charts.categories = new Chart(ctx, {
      type: 'doughnut',
      data: {
        labels: cats.labels || [],
        datasets: [{
          data: cats.data || [],
          backgroundColor: ['#0A84FF', '#30D158', '#FF9F0A', '#BF5AF2', '#64D2FF', '#FF453A', '#8E8E93'],
          borderWidth: 0
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: 'bottom',
            labels: { color: '#9FA4B2', font: { size: 11 } }
          }
        }
      }
    });
  }

  // ==========================================
  // Interactive AI Chart Studio
  // ==========================================
  async function handleGenerateCustomChart(promptText = null) {
    if (!pyApi) return;
    const prompt = (promptText || (elements.inputChartPrompt ? elements.inputChartPrompt.value : '')).trim();
    if (!prompt) {
      showToast('يرجى كتابة ما تود رسمه أو مقارنته أولاً.', 'warning');
      return;
    }

    if (elements.btnGenerateCustomChart) {
      elements.btnGenerateCustomChart.disabled = true;
      elements.btnGenerateCustomChart.innerHTML = `<span>جاري التوليد بالذكاء الاصطناعي...</span>`;
    }

    try {
      const res = await pyApi.generate_custom_chart(prompt);
      if (res && res.success) {
        if (elements.aiCustomChartContainer) elements.aiCustomChartContainer.classList.remove('hidden');
        if (elements.aiCustomChartTitle) elements.aiCustomChartTitle.textContent = res.title || prompt;
        if (elements.aiCustomChartSummary) elements.aiCustomChartSummary.textContent = `💡 ${res.summary || ''}`;

        renderCustomChart(res);
        if (res.suggested_charts && res.suggested_charts.length > 0) {
          renderChartDynamicSuggestions(res.suggested_charts);
        }
        if (elements.aiCustomChartContainer) {
          elements.aiCustomChartContainer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      } else {
        showToast(`❌ ${res.error || 'تعذر توليد الرسم البياني لهذا الطلب'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ أثناء توليد الرسم: ${e}`, 'error');
    } finally {
      if (elements.btnGenerateCustomChart) {
        elements.btnGenerateCustomChart.disabled = false;
        elements.btnGenerateCustomChart.innerHTML = `
          <svg width="14" height="14"><use href="#icon-chart"></use></svg>
          <span>توليد وتحديث الرسم</span>
        `;
      }
    }
  }

  function renderCustomChart(cfg) {
    if (!elements.canvasCustomChart) return;
    if (charts.custom) charts.custom.destroy();

    const ctx = elements.canvasCustomChart.getContext('2d');
    const isPieOrDoughnut = cfg.chart_type === 'doughnut' || cfg.chart_type === 'pie';

    charts.custom = new Chart(ctx, {
      type: cfg.chart_type || 'bar',
      data: {
        labels: cfg.labels || [],
        datasets: [{
          label: cfg.metric_name || 'القيمة',
          data: cfg.values || [],
          backgroundColor: cfg.backgroundColors || 'rgba(56, 189, 248, 0.75)',
          borderColor: cfg.borderColors || '#38bdf8',
          borderWidth: 1.5,
          borderRadius: isPieOrDoughnut ? 0 : 6,
          fill: cfg.chart_type === 'line' ? false : true
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            display: isPieOrDoughnut,
            position: 'bottom',
            labels: { color: '#9FA4B2', font: { size: 11 } }
          },
          tooltip: {
            backgroundColor: 'rgba(15, 23, 42, 0.9)',
            borderColor: 'rgba(255, 255, 255, 0.1)',
            borderWidth: 1,
            titleColor: '#ffffff',
            bodyColor: '#38bdf8'
          }
        },
        scales: isPieOrDoughnut ? {} : {
          x: {
            grid: { display: false },
            ticks: { color: '#9FA4B2', font: { size: 11 } }
          },
          y: {
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: { color: '#9FA4B2', font: { size: 11 } }
          }
        }
      }
    });
  }

  async function exportChartToImage(canvasElement, chartTitle = 'chart') {
    if (!canvasElement) {
      showToast('الرسم البياني غير متوفر حالياً لحفظه.', 'warning');
      return;
    }
    try {
      const origWidth = canvasElement.width || canvasElement.clientWidth || 800;
      const origHeight = canvasElement.height || canvasElement.clientHeight || 450;
      
      const offscreen = document.createElement('canvas');
      const scale = 2; // High-res retina 2x export
      const headerHeight = 70;
      const pad = 24;
      
      offscreen.width = (origWidth + pad * 2) * scale;
      offscreen.height = (origHeight + headerHeight + pad * 2) * scale;
      
      const ctx = offscreen.getContext('2d');
      ctx.scale(scale, scale);
      
      const totalW = origWidth + pad * 2;
      const totalH = origHeight + headerHeight + pad * 2;
      
      // Modern Apple dark background
      ctx.fillStyle = '#0f172a';
      ctx.fillRect(0, 0, totalW, totalH);
      
      // Top elegant accent line
      const grad = ctx.createLinearGradient(0, 0, totalW, 0);
      grad.addColorStop(0, '#0A84FF');
      grad.addColorStop(0.5, '#5E5CE6');
      grad.addColorStop(1, '#30D158');
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, totalW, 4);
      
      // System Watermark (Left-aligned) — measure width first to prevent overlap
      const watermarkText = (currentBranding && currentBranding.watermark_text)
        ? currentBranding.watermark_text
        : 'AI Store Manager | مساعد المدير الذكي';
      ctx.fillStyle = '#94a3b8';
      ctx.font = '12px Cairo, "Segoe UI", sans-serif';
      ctx.textAlign = 'left';
      const watermarkW = ctx.measureText(watermarkText).width;
      ctx.fillText(watermarkText, pad, 38);

      // Chart Title (Right-aligned for Arabic RTL) — safely truncated within remaining space
      ctx.fillStyle = '#f8fafc';
      ctx.font = 'bold 16px Cairo, "Segoe UI", sans-serif';
      ctx.textAlign = 'right';
      const maxTitleWidth = Math.max(120, totalW - pad * 2 - watermarkW - 24);
      let safeTitle = String(chartTitle || 'رسم بياني');
      if (ctx.measureText(safeTitle).width > maxTitleWidth) {
        while (safeTitle.length > 3 && ctx.measureText(safeTitle + '...').width > maxTitleWidth) {
          safeTitle = safeTitle.slice(0, -1);
        }
        safeTitle = safeTitle + '...';
      }
      ctx.fillText(safeTitle, totalW - pad, 38);
      
      // Subtle separator line
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad, 54);
      ctx.lineTo(totalW - pad, 54);
      ctx.stroke();
      
      // Draw Chart
      ctx.drawImage(canvasElement, pad, headerHeight);
      
      const safeName = String(chartTitle || 'chart').replace(/[/\\?%*:|"<>]/g, '_').trim() || 'chart';
      const dataUrl = offscreen.toDataURL('image/png');

      // فتح نافذة اختيار مكان الحفظ للمستخدم مباشرة (Save As Dialog)
      if (pyApi && pyApi.save_chart_image) {
        const res = await pyApi.save_chart_image(dataUrl, safeName);
        if (res && res.success) {
          showToast(`✅ ${res.message}`, 'success');
        } else if (res && res.cancelled) {
          return;
        } else if (res && res.error) {
          showToast(`❌ ${res.error}`, 'error');
        }
      } else {
        const a = document.createElement('a');
        a.download = `${safeName}.png`;
        a.href = dataUrl;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }
    } catch (err) {
      console.error('Error exporting chart image:', err);
      showToast('تعذر حفظ صورة الرسم: ' + err, 'error');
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
      btn.className = 'chart-preset-pill dynamic-ai-pill';
      btn.setAttribute('data-prompt', prompt);
      btn.innerHTML = `✨ ${escapeHtml(prompt)}`;
      btn.addEventListener('click', () => {
        if (elements.inputChartPrompt) {
          elements.inputChartPrompt.value = prompt;
        }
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
        if (elements.poSummaryPill) {
          const costPart = poRes.has_cost_data
            ? ` • التكلفة التقديرية: ${poRes.estimated_total_cost === '••••' ? '••••' : Number(poRes.estimated_total_cost || 0).toLocaleString()}`
            : '';
          elements.poSummaryPill.textContent = `أمر الشراء (${days} يوم): ${poRes.total_units_to_order || 0} وحدة (${poRes.total_items || 0} صنف)${costPart}`;
        }
      }
      renderLowStockTable(currentLowStockData);
    } catch (e) {
      console.error('Error loading low stock:', e);
    }
  }

  function renderLowStockTable(items) {
    elements.tbodyLowStock.innerHTML = '';
    if (!items || items.length === 0) {
      elements.tbodyLowStock.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--apple-green); padding: 30px;">✅ لا توجد أصناف وصلت لحد النفاد حالياً، جميع الأرصدة فوق مستوى الأمان.</td></tr>`;
      return;
    }

    items.forEach(it => {
      const tr = document.createElement('tr');
      const qtyVal = Number(it.current_stock ?? it.quantity ?? it.qty ?? 0);
      const minVal = Number(it.safety_limit ?? it.min_reorder_level ?? it.min_limit ?? 5);
      const isOut = qtyVal <= 0;
      const poKey = `${it.product_code || ''}::${it.product_name || ''}::${it.branch_name || ''}`;
      const orderQty = currentPoQtyMap[poKey] ?? it.needed_units ?? Math.max(1, minVal * 2 - qtyVal);
      const statusText = isOut ? 'نفد تماماً' : 'أوشك على النفاد';
      const badgeClass = isOut ? 'badge-stock-out' : 'badge-stock-critical';

      // Urgency badge calculation & styling
      const estDays = it.estimated_days ?? (isOut ? 0 : null);
      const urgencyBadge = it.urgency_badge || (isOut ? 'نفد بالكامل (0 يوم)' : 'لا توجد بيانات سحب');
      let urgencyStyle = 'background: rgba(255, 69, 58, 0.15); color: #ff453a; border: 1px solid rgba(255, 69, 58, 0.3);';
      if (!isOut && estDays > 7) {
        urgencyStyle = 'background: rgba(94, 92, 230, 0.15); color: #af52de; border: 1px solid rgba(94, 92, 230, 0.3);';
      } else if (!isOut && estDays > 3) {
        urgencyStyle = 'background: rgba(255, 159, 10, 0.15); color: #ff9f0a; border: 1px solid rgba(255, 159, 10, 0.3);';
      } else if (estDays === null) {
        urgencyStyle = 'background: rgba(142, 142, 147, 0.15); color: #9FA4B2; border: 1px solid rgba(142, 142, 147, 0.3);';
      }

      const costDisplay = it.cost_price === '••••'
        ? '••••'
        : (it.cost_price !== undefined && it.cost_price !== null ? `${it.cost_price} ${currentCurrencySymbol}`.trim() : '-');

      tr.innerHTML = `
        <td><span class="${badgeClass}">${statusText}</span></td>
        <td style="font-weight: 600;">${escapeHtml(it.name || it.item_name || it.product_name || '-')}<div style="font-size: 11px; font-weight: 400; color: var(--text-secondary);">${escapeHtml(it.branch_name || '')}</div></td>
        <td style="color: var(--text-secondary);">${escapeHtml(it.category || it.category_name || it.dept || '-')}</td>
        <td style="font-weight: 700; color: ${isOut ? 'var(--apple-red)' : 'var(--apple-orange)'};">${qtyVal}</td>
        <td>
          <span style="display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 600; ${urgencyStyle}">
            ${escapeHtml(urgencyBadge)}
          </span>
        </td>
        <td>${minVal}</td>
        <td style="color: #60a5fa; font-weight: 600;">${orderQty > 0 ? `+${orderQty} قطعة` : 'لا يلزم'}</td>
        <td>${escapeHtml(costDisplay)}</td>
      `;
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
    const headers = ['الحالة', 'اسم الصنف', 'الفرع', 'القسم', 'الرصيد المتبقي', 'معدل النفاد والمدة التقديرية', 'حد الأمان', 'العجز التقديري', 'سعر التكلفة'];
    const rows = currentLowStockData.map(it => [
      it.deficit_type || (it.quantity <= 0 ? 'نفد تماماً' : 'أوشك على النفاد'),
      it.name || it.item_name || it.product_name || '',
      it.branch_name || '',
      it.category || it.category_name || it.dept || '',
      it.current_stock || it.quantity || it.qty || 0,
      it.urgency_badge || '-',
      it.safety_limit || it.min_reorder_level || it.min_limit || 10,
      it.needed_units || Math.max(0, (it.min_reorder_level || 5) - (it.quantity || 0)),
      it.cost_price || ''
    ]);
    exportReportToExcel('كشف_النواقص_وإعادة_التوريد', headers, rows);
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
        elements.selectExplorerTable.innerHTML = `<option value="">لا توجد جداول</option>`;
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
        elements.badgeTableRows.textContent = `${totalTableRows} صف (معروض ${currentExplorerData.rows.length})`;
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
    if (elements.explorerPageInfo) {
      elements.explorerPageInfo.textContent = `صفحة ${currentPage} من ${totalPages}`;
    }
    if (elements.btnExplorerPrev) {
      elements.btnExplorerPrev.disabled = (offset || 0) <= 0;
    }
    if (elements.btnExplorerNext) {
      elements.btnExplorerNext.disabled = ((offset || 0) + (limit || 100)) >= (totalRows || 0);
    }
  }

  function renderExplorerTable(columns, rows) {
    elements.theadExplorer.innerHTML = '';
    elements.tbodyExplorer.innerHTML = '';

    if (!columns || columns.length === 0) {
      elements.tbodyExplorer.innerHTML = `<tr><td style="text-align: center; color: var(--text-muted); padding: 20px;">الجدول فارغ أو لا يحتوي على أعمدة</td></tr>`;
      return;
    }

    const trHead = document.createElement('tr');
    columns.forEach(col => {
      const th = document.createElement('th');
      th.textContent = col;
      trHead.appendChild(th);
    });
    elements.theadExplorer.appendChild(trHead);

    rows.forEach(row => {
      const tr = document.createElement('tr');
      row.forEach(val => {
        const td = document.createElement('td');
        td.textContent = val;
        tr.appendChild(td);
      });
      elements.tbodyExplorer.appendChild(tr);
    });
  }

  async function exportExplorerTableToExcel() {
    if (!pyApi || !currentExplorerData.table) return;
    try {
      const res = typeof pyApi.export_explorer_excel === 'function'
        ? await pyApi.export_explorer_excel(currentExplorerData.table)
        : await pyApi.export_excel(currentExplorerData.table, currentExplorerData.headers, currentExplorerData.rows);
      if (res && res.success) {
        showToast(`✅ ${res.message}`, 'success');
      } else {
        showToast(`❌ ${res?.error || 'حدث خطأ أثناء تصدير الجدول'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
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
        showToast(`✅ ${res.message}`, 'success');
      } else {
        showToast(`❌ ${res.error || 'حدث خطأ أثناء تصدير الملف'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
    }
  }

  async function exportReportToPdf(title, headers, rows, summary = '') {
    if (!pyApi || typeof pyApi.export_pdf !== 'function') return;
    try {
      const res = await pyApi.export_pdf(title, headers || [], rows || [], summary || '');
      if (res && res.success) {
        showToast(`📄 ${res.message}`, 'success');
      } else {
        showToast(`❌ ${res?.error || 'تعذر تصدير ملف PDF'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ أثناء تصدير PDF: ${e}`, 'error');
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
    const label = document.getElementById('label-shortcuts-status');
    if (toggle) toggle.checked = !!cfg.enabled;
    if (label) {
      label.textContent = cfg.enabled ? 'مفعلة' : 'معطلة';
      label.style.color = cfg.enabled ? 'var(--apple-green)' : 'var(--text-tertiary)';
    }

    if (cfg.bindings) {
      for (const [action, binding] of Object.entries(cfg.bindings)) {
        const badge = document.getElementById(`badge-key-${action}`);
        if (badge) {
          badge.innerHTML = formatShortcutHtml(binding);
        }
      }
    }
  }

  function startRecordingShortcut(action, btnElement) {
    if (activeRecordingAction && recordingAbortController) {
      recordingAbortController.abort();
    }

    activeRecordingAction = action;
    recordingAbortController = new AbortController();
    const { signal } = recordingAbortController;

    btnElement.textContent = 'اضغط الزرين الآن... (Esc للإلغاء)';
    btnElement.classList.add('recording');

    const finish = () => {
      if (recordingAbortController) {
        recordingAbortController.abort();
      }
      btnElement.textContent = 'تغيير';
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
        showToast('⚠️ هذا الاختصار مستخدم بالفعل لإجراء آخر، يرجى اختيار مفاتيح مختلفة.', 'warning');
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
        showToast('✅ تم استعادة اختصارات لوحة المفاتيح الافتراضية بنجاح.', 'success');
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

    // إظهار زر الإغلاق (X) وزر الإلغاء فقط عند الدخول الاختياري، وإخفاؤهما إجبارياً في التشغيل الأول
    if (elements.btnCloseWizard) {
      elements.btnCloseWizard.style.display = isWizardFirstRun ? 'none' : 'flex';
    }
    if (elements.btnCancelWizard) {
      elements.btnCancelWizard.style.display = isWizardFirstRun ? 'none' : 'inline-flex';
    }

    elements.wizardModal.classList.add('open');
  }

  function closeSetupWizard() {
    if (recordingAbortController) {
      recordingAbortController.abort();
      recordingAbortController = null;
      activeRecordingAction = null;
      document.querySelectorAll('.btn-change-shortcut.recording').forEach(b => {
        b.textContent = 'تغيير';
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
        statusEl.textContent = '⚠️ يرجى اختيار مسار الملف أولاً.';
        statusEl.className = 'wizard-conn-status status-err';
      }
      return;
    }
    if (['sqlserver', 'postgres', 'mysql'].includes(srcType) && !cloudConfig?.database) {
      if (statusEl) {
        statusEl.textContent = '⚠️ يرجى إدخال اسم قاعدة البيانات أولاً.';
        statusEl.className = 'wizard-conn-status status-err';
      }
      return;
    }

    if (statusEl) {
      statusEl.textContent = '⏳ جاري اختبار الاتصال بدون تعديل بياناتك الحالية...';
      statusEl.className = 'wizard-conn-status';
    }
    if (elements.btnWizardTestConn) elements.btnWizardTestConn.disabled = true;

    try {
      const res = await pyApi.test_data_connection(srcType, filePath, cloudConfig);
      if (res && res.success) {
        if (statusEl) {
          statusEl.textContent = `🟢 ${res.message}`;
          statusEl.className = 'wizard-conn-status status-ok';
        }
      } else {
        if (statusEl) {
          statusEl.textContent = `🔴 ${res?.error || 'فشل الاتصال بالمصدر المحدد'}`;
          statusEl.className = 'wizard-conn-status status-err';
        }
      }
    } catch (e) {
      if (statusEl) {
        statusEl.textContent = `🔴 خطأ: ${e}`;
        statusEl.className = 'wizard-conn-status status-err';
      }
    } finally {
      if (elements.btnWizardTestConn) elements.btnWizardTestConn.disabled = false;
    }
  }

  async function handleLoadDemoData() {
    if (!pyApi) return;
    closeSetupWizard();
    showAnalyzingOverlay('جاري تحميل متجر العرض النموذجي (Demo)...', 'يقوم النموذج بفحص بيانات المتجر وتكييف الواجهة وبناء مؤشرات الأداء تلقائياً');
    try {
      const res = await pyApi.load_demo_data();
      if (res && res.success) {
        isWizardFirstRun = false;
        await refreshAllData();
        showToast('✅ تم تحميل بيانات المتجر النموذجي بنجاح.', 'success');
      } else {
        showToast(`❌ ${res.error || 'فشل تحميل بيانات المتجر النموذجي'}`, 'error');
        if (isWizardFirstRun) openSetupWizard(true);
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
      if (isWizardFirstRun) openSetupWizard(true);
    } finally {
      hideAnalyzingOverlay();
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
    elements.importReportBody.innerHTML = tables.map(t => `
      <div class="import-table">
        <div class="import-table-title">${escapeHtml(t.name.replace(/_/g, ' '))} <span>${escapeHtml(t.kind_label)} · ${Number(t.rows).toLocaleString()} سطر${t.source ? ` · <bdi dir="ltr">${escapeHtml(t.source)}</bdi>` : ''}</span></div>
        ${(t.notes || []).map(n => `<div class="import-note">${escapeHtml(n)}</div>`).join('')}
        <div class="import-columns">
          ${t.columns.map(c => `<label><span dir="auto" title="${escapeHtml(c.original)}">${escapeHtml(c.original.split('.').reverse().join(' · '))}</span>
            <select class="wizard-file-input select-compact" data-column="${escapeHtml(c.original)}" data-role="${escapeHtml(c.role)}">${options(c.role)}</select></label>`).join('')}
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
        showToast('✅ انحفظت معاني الأعمدة وانقرأت البيانات من جديد.', 'success');
      } else {
        showToast(`❌ ${(res && res.error) || 'ما قدرت أحفظ معاني الأعمدة'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
    } finally {
      elements.btnSaveColumns.disabled = false;
    }
  }

  async function saveSetupWizard() {
    if (!pyApi) return;
    const { srcType, filePath, cloudConfig } = collectWizardConnectionParams();

    if (!['sqlserver', 'postgres', 'mysql'].includes(srcType)) {
      if (!filePath) {
        if (elements.wizardConnStatus) {
          elements.wizardConnStatus.textContent = '⚠️ يرجى اختيار مسار الملف أولاً.';
          elements.wizardConnStatus.className = 'wizard-conn-status status-err';
        }
        showToast('يرجى اختيار مسار الملف أولاً.', 'warning');
        return;
      }
    } else if (!cloudConfig?.database) {
      if (elements.wizardConnStatus) {
        elements.wizardConnStatus.textContent = '⚠️ يرجى إدخال اسم قاعدة البيانات.';
        elements.wizardConnStatus.className = 'wizard-conn-status status-err';
      }
      showToast('يرجى إدخال اسم قاعدة البيانات.', 'warning');
      return;
    }

    closeSetupWizard();
    showAnalyzingOverlay('جاري استكشاف وتحليل قاعدة البيانات بالذكاء الاصطناعي...', 'يقوم نموذج Qwen 3 بفهم الجداول والأعمدة وتكييف الواجهة وبناء المؤشرات تلقائياً');
    elements.btnSaveWizard.textContent = 'جاري الاتصال والمزامنة...';
    try {
      const res = await pyApi.update_data_source(srcType, filePath, cloudConfig);
      if (res && res.success) {
        isWizardFirstRun = false;
        await refreshAllData();
        showToast(`✅ ${res.message || 'تم ربط مصدر البيانات بنجاح.'}`, 'success');
      } else {
        showToast(`❌ ${res.error || 'فشل الاتصال'}`, 'error');
        if (isWizardFirstRun) openSetupWizard(true);
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
      if (isWizardFirstRun) openSetupWizard(true);
    } finally {
      elements.btnSaveWizard.textContent = 'ربط ومزامنة البيانات الآن';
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
      elements.brandLogoImg.src = brand.has_custom_logo && brand.logo_data_url
        ? brand.logo_data_url
        : 'assets/app_icon.png';
    }
    if (elements.brandCompanyInput && brand.company_name !== undefined) {
      elements.brandCompanyInput.value = brand.company_name || '';
    }
    if (elements.brandSubtitleInput && brand.subtitle !== undefined) {
      elements.brandSubtitleInput.value = brand.subtitle || '';
    }
    if (elements.brandWatermarkInput) {
      elements.brandWatermarkInput.value = brand.is_customized ? (brand.watermark_text || '') : '';
    }
    if (elements.brandCustomBadge) {
      elements.brandCustomBadge.textContent = brand.is_customized ? 'هوية العميل مفعلة' : 'الهوية الافتراضية';
    }
    if (elements.brandLogoFilename) {
      elements.brandLogoFilename.textContent = brand.has_custom_logo ? 'شعار مخصص مفعل' : 'لا يوجد شعار مخصص';
    }
  }

  function applyPrivacyHeaderBadge(privacy) {
    if (!elements.btnHeaderPrivacy || !privacy) return;
    if (privacy.locked) {
      elements.btnHeaderPrivacy.classList.add('privacy-locked');
      elements.btnHeaderPrivacy.title = 'وضع الموظف مفعل (التكاليف مخفية) — انقر لفتح وضع المدير';
    } else {
      elements.btnHeaderPrivacy.classList.remove('privacy-locked');
      elements.btnHeaderPrivacy.title = privacy.enabled
        ? 'وضع المدير مفتوح — انقر لقفل أو إدارة رمز PIN'
        : 'قفل خصوصية المدير (إخفاء التكلفة والأرباح)';
    }
  }

  function renderPeriodComparison(comp, curr = '') {
    const strip = document.getElementById('period-comparison-strip');
    if (!strip) return;
    if (!comp || !comp.has_comparison) {
      strip.classList.add('hidden');
      return;
    }
    strip.classList.remove('hidden');
    const pairs = [
      { key: 'weekly', data: comp.weekly },
      { key: 'monthly', data: comp.monthly }
    ];
    pairs.forEach(({ key, data }) => {
      if (!data) return;
      const valEl = document.getElementById(`comp-${key}-val`);
      const deltaEl = document.getElementById(`comp-${key}-delta`);
      const subEl = document.getElementById(`comp-${key}-sub`);
      if (valEl) valEl.textContent = `${Number(data.current || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })} ${curr}`.trim();
      if (deltaEl) {
        if (data.delta_pct === null || data.delta_pct === undefined) {
          deltaEl.textContent = 'جديد';
          deltaEl.className = 'period-delta-badge';
        } else {
          const sign = data.delta_pct >= 0 ? '+' : '';
          deltaEl.textContent = `\u200e${sign}${data.delta_pct}%`;
          deltaEl.className = `period-delta-badge ${data.delta_pct >= 0 ? 'up' : 'down'}`;
        }
      }
      if (subEl) {
        subEl.textContent = `السابق: ${Number(data.previous || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })} (${data.current_tx || 0} مقابل ${data.previous_tx || 0} حركة)`;
      }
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
          elements.licenseStatusBadge.style.color = lic.color || '';
          const licenseSection = document.getElementById('license-section');
          if (licenseSection) licenseSection.style.display = lic.status === 'open' ? 'none' : '';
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
        const cnt = audit?.summary?.total_alerts || 0;
        elements.badgeAuditCount.textContent = String(cnt);
        if (cnt > 0) elements.badgeAuditCount.classList.remove('hidden');
        else elements.badgeAuditCount.classList.add('hidden');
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
      const cnt = s.total_alerts || 0;
      if (elements.badgeAuditCount) {
        elements.badgeAuditCount.textContent = String(cnt);
        if (cnt > 0) elements.badgeAuditCount.classList.remove('hidden');
        else elements.badgeAuditCount.classList.add('hidden');
      }
      if (elements.auditSummaryPills) {
        const frozenVal = s.frozen_capital_display || `${Number(s.frozen_capital || 0).toLocaleString()} ${curr}`.trim();
        elements.auditSummaryPills.innerHTML = `
          <span class="report-badge">إجمالي الملاحظات: ${cnt}</span>
          <span class="audit-sev-badge audit-sev-critical">حرجة: ${s.critical || 0}</span>
          <span class="audit-sev-badge audit-sev-warning">تحذيرات: ${s.warning || 0}</span>
          <span class="report-badge">رأس المال البطيء: ${escapeHtml(frozenVal)}</span>
        `;
      }
      if (elements.tbodyAuditAlerts) {
        elements.tbodyAuditAlerts.innerHTML = '';
        const alerts = audit.alerts || [];
        if (alerts.length === 0) {
          elements.tbodyAuditAlerts.innerHTML = `<tr><td colspan="4" style="text-align: center; padding: 24px; color: var(--apple-green);">✅ سجل المتجر سليم: لا توجد ملاحظات تسعير خاسر أو بضاعة راكدة حرجة.</td></tr>`;
          return;
        }
        alerts.forEach(al => {
          const tr = document.createElement('tr');
          const sevCls = al.severity === 'critical' ? 'audit-sev-critical' : (al.severity === 'warning' ? 'audit-sev-warning' : 'audit-sev-info');
          tr.innerHTML = `
            <td><span class="audit-sev-badge ${sevCls}">${escapeHtml(al.badge || 'تنبيه')}</span></td>
            <td style="font-weight: 600;">${escapeHtml(al.title || '')}</td>
            <td style="color: var(--text-secondary); font-size: 12px;">${escapeHtml(al.detail || '')}</td>
            <td><button type="button" class="btn-audit-ask">شوف التحليل</button></td>
          `;
          const askBtn = tr.querySelector('.btn-audit-ask');
          if (askBtn) {
            askBtn.addEventListener('click', () => {
              elements.auditRadarDialog.close('action');
              switchTab('tab-chat');
              if (elements.chatInput) {
                elements.chatInput.value = al.suggested_question || al.title || '';
                handleSendMessage();
              }
            });
          }
          elements.tbodyAuditAlerts.appendChild(tr);
        });
      }
    } catch (e) {
      showToast(`تعذر تشغيل رادار التدقيق: ${e}`, 'error');
    }
  }

  async function openPrivacyDialog() {
    if (!elements.privacyPinDialog || !pyApi || !pyApi.get_privacy_status) return;
    const st = await pyApi.get_privacy_status();
    applyPrivacyHeaderBadge(st);
    if (elements.privacyStatusDesc) elements.privacyStatusDesc.textContent = `الحالة الحالية: ${st.label}`;
    if (elements.inputPinUnlock) elements.inputPinUnlock.value = '';
    if (elements.inputPinNew) elements.inputPinNew.value = '';

    if (st.locked) {
      elements.privacyUnlockGroup?.classList.remove('hidden');
      elements.privacySetupGroup?.classList.add('hidden');
      elements.btnPinLockNow?.classList.add('hidden');
      elements.btnPinDisable?.classList.add('hidden');
    } else if (st.enabled) {
      elements.privacyUnlockGroup?.classList.add('hidden');
      elements.privacySetupGroup?.classList.remove('hidden');
      elements.btnPinLockNow?.classList.remove('hidden');
      elements.btnPinDisable?.classList.remove('hidden');
    } else {
      elements.privacyUnlockGroup?.classList.add('hidden');
      elements.privacySetupGroup?.classList.remove('hidden');
      elements.btnPinLockNow?.classList.add('hidden');
      elements.btnPinDisable?.classList.add('hidden');
    }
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
    showToast('⏳ جاري إعداد وتصدير التقرير التنفيذي الدوري الشامل PDF...', 'info');
    try {
      const res = await pyApi.export_executive_brief_pdf();
      if (res && res.success) {
        showToast(`✅ ${res.message}`, 'success');
      } else {
        showToast(`❌ ${res?.error || 'تعذر إنشاء التقرير التنفيذي'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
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
        showToast(`✅ ${res.message}`, 'success');
      } else {
        showToast(`❌ ${res?.error || 'تعذر تصدير أمر الشراء'}`, 'error');
      }
    } catch (e) {
      showToast(`❌ خطأ: ${e}`, 'error');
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
        if (guideEl) guideEl.textContent = p.guide;
      });
    });

    if (elements.btnPickBrandLogo) {
      elements.btnPickBrandLogo.addEventListener('click', async () => {
        if (!pyApi || !pyApi.pick_brand_logo) return;
        const res = await pyApi.pick_brand_logo();
        if (res && res.success && res.path) {
          pendingLogoSourcePath = res.path;
          clearBrandLogoPending = false;
          if (elements.brandLogoFilename) elements.brandLogoFilename.textContent = `محدد: ${res.filename || res.path}`;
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
          showToast(`✅ ${res.message}`, 'success');
        } else {
          showToast(`❌ ${res?.error || 'تعذر حفظ الهوية'}`, 'error');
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
        showToast('✅ تم استعادة الهوية الافتراضية للتطبيق.', 'info');
      });
    }

    if (elements.btnCopyHwid) {
      elements.btnCopyHwid.addEventListener('click', async () => {
        const hwid = (elements.licenseHwidCode ? elements.licenseHwidCode.textContent : '').trim();
        if (!hwid) return;
        try {
          if (navigator.clipboard) await navigator.clipboard.writeText(hwid);
          showToast(`📋 تم نسخ بصمة الجهاز: ${hwid}`, 'success');
        } catch (_) {
          showToast(`بصمة الجهاز: ${hwid}`, 'info');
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
          showToast(`✅ ${res.message}`, 'success');
        } else {
          showToast(`❌ ${res?.error || 'فشل تفعيل المفتاح'}`, 'error');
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
        showToast(`🔒 ${res?.message || 'تم القفل.'}`, 'info');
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
          showToast(`🔓 ${res.message}`, 'success');
        } else {
          showToast(`❌ ${res?.error || 'أدخل رمز PIN الحالي في حقل الرمز أولاً.'}`, 'error');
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
          showToast(`✅ ${res.message || 'تم تحديث الخصوصية بنجاح.'}`, 'success');
        } else {
          showToast(`❌ ${res?.error || 'فشلت العملية'}`, 'error');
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

  // Bootstrap
  window.addEventListener('DOMContentLoaded', initApp);

})();
