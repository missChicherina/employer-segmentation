// BUG-01 EXPORT PATCH V2 2026-12-06. Authenticated fetch + blob download.

const state = {
    batches: [],
    employers: [],
    workingRecords: new Map(),
    runs: [],
    analytics: null,
    analyticsRuns: [],
    analyticsPage: 1,
    analyticsPageSize: 50,
    analyticsSelected: [],
    profiles: null,
    selections: [],
    bulkPreviewSignature: null,
    b2bPreviewSignature: null,
    payrollPreviewSignature: null,
};

const $ = (id) => document.getElementById(id);
// V38: credentials are kept only in memory for this tab, never localStorage.
let authHeaderV38 = null;
let authRoleV38 = null;
function showLoginV38() {
    const panel = $('auth-v38');
    if (panel) { panel.hidden = false; $('auth-v38-username').focus(); }
}
function hideLoginV38() {
    const panel = $('auth-v38');
    if (panel) panel.hidden = true;
}
function basicHeaderV38(username, password) {
    const bytes = new TextEncoder().encode(`${username}:${password}`);
    let binary = '';
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    return `Basic ${btoa(binary)}`;
}



// Отправка запроса к FastAPI
async function api(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (authHeaderV38) headers.set('Authorization', authHeaderV38);
    const response = await fetch(url, {...options, headers, cache: 'no-store'});
    if (response.status === 401) showLoginV38();

    let data;

    try {
        data = await response.json();
    } catch {
        throw new Error("Сервер вернул некорректный ответ.");
    }

    if (!response.ok) {
        let detail = data.detail || "Ошибка сервера.";

        if (Array.isArray(detail)) {
            detail = detail.map((item) => item.msg).join("; ");
        }

        throw new Error(String(detail));
    }

    return data;
}


// Отображение сообщений
function showMessage(message, isError = false) {
    const element = $("message");

    element.textContent = message;
    element.classList.toggle("error", isError);
    element.hidden = false;
}

function clearMessage() {
    $("message").hidden = true;
}


// Создание безопасной ячейки таблицы
function addCell(row, value, heading = false) {
    const cell = document.createElement(
        heading ? "th" : "td"
    );

    cell.textContent = (
        value === null ||
        value === undefined ||
        value === ""
    ) ? "Нет данных" : String(value);

    row.appendChild(cell);
    return cell;
}


// Заполнение таблицы
function fillTable(bodyId, rows, fields) {
    const body = $(bodyId);
    body.replaceChildren();

    for (const item of rows) {
        const row = document.createElement("tr");

        for (const field of fields) {
            addCell(row, item[field]);
        }

        body.appendChild(row);
    }
}


// Переключение разделов
function openPage(pageName) {
    clearMessage();

    document.querySelectorAll(".page").forEach((page) => {
        page.classList.toggle(
            "active",
            page.id === `page-${pageName}`
        );
    });

    document.querySelectorAll(".nav-button").forEach((button) => {
        button.classList.toggle(
            "active",
            button.dataset.page === pageName
        );
    });

    // Keep the current navigation group visible and preserve access to all tools.
    const currentButton=document.querySelector(`.nav-button[data-page="${pageName}"]`);
    if(currentButton) {
        const group=currentButton.closest('.nav-group');
        if(group) group.open=true;
    }
    const workflowGroups={upload:0,employers:0,'data-quality':0,'history-audit':0,
        analysis:1,results:1,analytics:1,profiles:1,'cluster-showcase':1,'clustering-comparison':1,
        'ml-showcase':2,anomalies:2,'quality-monitor':2,
        selections:3,b2b:3,payroll:3,comparison:3};
    const step=workflowGroups[pageName];
    document.querySelectorAll('.workflow-link').forEach((button,i)=>{
        button.classList.toggle('current',i===step);
        if(i===step) button.setAttribute('aria-current','step');
        else button.removeAttribute('aria-current');
    });

    if (pageName === "data-quality") {
        loadDataQualitySelection();
    }

    if (pageName === "clustering-comparison") {
        loadComparisonRunsV23();
    }

    if (pageName === "quality-monitor") {
        loadQualityMonitor();
    }

    if (pageName === "anomalies") {
        loadAnomalySelection();
    }

    if (pageName === "history-audit") {
        loadHistorySources();
    }

    if (pageName === "cluster-showcase") {
        loadClusterViewRuns();
    }

    if (pageName === "ml-showcase") {
        loadShowcase();
        loadPredictionJournal();
    }

    if (pageName === "comparison") {
        loadComparisonSelections();
    }

    if (pageName === "payroll") {
        loadPayrollSelections();
    }

    if (pageName === "b2b") {
        loadB2BSelections();
    }

    if (pageName === "selections") {
        loadSelections();
    }

    if (pageName === "profiles") {
        loadProfileRuns();
    }

    if (pageName === "analytics") {
        loadAnalyticsRuns();
    }

    if (pageName === "employers") {
        loadEmployers();
    }

    // if (pageName === "results") {
    //     loadRuns();
    // }
    if (pageName === "results" && !$("results-run").value) {
    loadRuns();
    }
}


// Заполняем список загрузок
function fillBatchSelect(selectId) {
    const select = $(selectId);
    const previousValue = select.value;

    select.replaceChildren();

    for (const batch of state.batches.filter(b => b.status === "COMPLETED")) {
        const option = document.createElement("option");

        option.value = String(batch.batch_id);
        option.textContent =
            `№ ${batch.batch_id} | ` +
            `${batch.source_name} | ` +
            `${batch.snapshot_date}`;

        select.appendChild(option);
    }

    const previousExists = [...select.options].some(option => option.value === previousValue);

    if (previousExists) {
        select.value = previousValue;
    }
}


// Получаем историю загрузок
async function loadBatches() {
    const batches = await api("/api/batches");

    state.batches = batches;
    document.dispatchEvent(new Event("batches-loaded"));

    fillTable("batches-table", batches, [
        "batch_id",
        "source_name",
        "snapshot_date",
        "observations_count",
        "status",
    ]);

    for (const id of [
        "employers-batch",
        "analysis-batch",
        "results-batch",
        "analytics-batch",
        "profiles-batch",
        "selection-batch",
        "showcase-batch",
        "cluster-view-batch",
        "cc-batch",
        "dq-batch",
        "enrichment-batch",
        "enrichment-ml-batch",
        "outcome-batch",
        "outcome-readiness-batch",
        "outcome-temporal-batch",
        "outcome-dataset-batch",
        "outcome-csv-batch",
        "outcome-feature-timing-batch",
        "history-earlier",
        "history-later",
        "anomaly-batch",
        "showcase-journal-batch",
    ]) {
        fillBatchSelect(id);
    }
}


// Загрузка CSV или XLSX
async function uploadFile(event) {
    event.preventDefault();

    const file = $("upload-file").files[0];
    const snapshotDate = $("snapshot-date").value;

    if (!file || !snapshotDate) {
        showMessage(
            "Выбери файл и укажи дату среза.",
            true
        );
        return;
    }

    const button = $("upload-button");
    button.disabled = true;
    button.textContent = "Загрузка...";

    try {
        const form = new FormData();

        form.append("file", file);
        form.append("snapshot_date", snapshotDate);

        const result = await api("/api/imports", {
            method: "POST",
            body: form,
        });

        $("upload-result").hidden = false;
        $("upload-result").textContent =
            `Загрузка № ${result.batch_id} завершена.\n` +
            `Наблюдений: ${result.observations_created}\n` +
            `Новых организаций: ${result.employers_created}\n` +
            `Уже известных организаций: ${result.employers_reused}`;

        $("upload-form").reset();

        await loadBatches();

        showMessage("Файл успешно загружен.");
    } catch (error) {
        showMessage(error.message, true);
    } finally {
        button.disabled = false;
        button.textContent = "Загрузить файл";
    }
}


// Получение работодателей выбранной загрузки
async function loadEmployers() {
    const batchId = $("employers-batch").value;
    if ($("employer-card").open) $("employer-card").close();

    if (!batchId) {
        state.employers = [];
        fillTable("employers-table", [], []);
        $("employers-total").textContent =
            "Пока нет загруженных данных.";
        return;
    }

    try {
        const result = await api(
            `/api/employers?batch_id=${encodeURIComponent(batchId)}`
        );

        let overlays=[];
        try{overlays=await api(`/api/working-records/${encodeURIComponent(batchId)}`);}catch(e){showMessage('Рабочие карточки недоступны: '+e.message,true);}
        if($('employers-batch').value!==batchId)return;
        state.workingRecords=new Map((Array.isArray(overlays)?overlays:[]).map(r=>[r.inn,r]));
        state.employers = result.employers.map(r=>({...r,...(state.workingRecords.get(r.inn)?.values||{})}));
        filterEmployers();
    } catch (error) {
        showMessage(error.message, true);
    }
}


// Поиск по ИНН и названию
function filterEmployers() {
    const query = $("employers-search")
        .value.trim().toLowerCase();

    const filtered = state.employers.filter((item) => {
        if(state.workingRecords.get(item.inn)?.archived&&!$("employers-show-archived").checked)return false;
        return (
            item.inn.toLowerCase().includes(query) ||
            item.name.toLowerCase().includes(query)
        );
    });

    const body = $("employers-table");
    body.replaceChildren();
    for (const item of filtered) {
        const row = document.createElement("tr");
        for (const field of [
            "inn", "name", "sme_category", "employee_count",
            "employee_year", "region_code", "okved_code"
        ]) {
            addCell(row, item[field]);
        }
        const action = document.createElement("td");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary-button";
        button.textContent = "Открыть";
        button.addEventListener("click", () => loadEmployerCard(item.inn));
        action.appendChild(button);
        row.appendChild(action);
        body.appendChild(row);
    }

    $("employers-total").textContent =
        `Показано ${filtered.length} из ${state.employers.length}`;
}


// Карточка относится к конкретной загрузке, не смешивает сведения разных срезов.
async function loadEmployerCard(inn) {
    const batchId = $("employers-batch").value;
    const card = $("employer-card");
    if (!card.open) card.showModal();
    $("employer-card-title").textContent = "Карточка работодателя";
    $("employer-card-context").textContent = "Загрузка сведений...";
    $("employer-card-fields").replaceChildren();
    $("rc3-card-editor").replaceChildren();
    try {
        const runs = await api(
            `/api/analysis-runs?batch_id=${encodeURIComponent(batchId)}`
        );
        const rulesRun = runs.find(item =>
            item.method === "RULES" && item.status === "COMPLETED"
        );
        const query = rulesRun ? `?run_id=${encodeURIComponent(rulesRun.run_id)}` : "";
        const data = await api(
            `/api/batches/${encodeURIComponent(batchId)}/employers/${encodeURIComponent(inn)}${query}`
        );
        // Запрос мог завершиться после переключения загрузки.
        if ($("employers-batch").value !== batchId) return;
        const original={...data};const rev=state.workingRecords.get(inn);Object.assign(data,rev?.values||{});
        $("employer-card-title").textContent = data.name;
        $("employer-card-context").textContent =
            `ИНН ${data.inn} | загрузка № ${data.batch_id} | срез ${data.snapshot_date}` + (rev?` · рабочая версия № ${rev.revision_id}${rev.archived?" · архив":""}. Сегментация относится к исходному наблюдению.`:"");
        const fields = [
            ["ОГРН", data.ogrn],
            ["Категория МСП", data.sme_category],
            ["Численность", data.employee_count],
            ["Отчетный год", data.employee_year],
            ["Код региона", data.region_code],
            ["Основной ОКВЭД", data.okved_code],
            ["Дата государственной регистрации", data.registration_date],
            ["Годовой доход", data.annual_income],
            ["Год дохода", data.income_year],
            ["Сегмент", data.segment_result?.segment],
            ["Статус сегментации", data.segment_result?.result_status],
            ["Основание сегментации", data.segment_result?.explanation],
        ];
        const body = $("employer-card-fields");
        for (const [label, value] of fields) {
            const row = document.createElement("tr");
            addCell(row, label, true);
            addCell(row, value);
            body.appendChild(row);
        }
        await rc3EmployerEditor(original,data,rev,batchId);
    } catch (error) {
        if ($("employers-batch").value !== batchId) return;
        $("employer-card-context").textContent = "Не удалось открыть карточку.";
        showMessage(error.message, true);
    }
}


async function rc3EmployerEditor(original,data,rev,batchId){
    const area=$('rc3-card-editor');if(!area)return;
    if(rev){const details=RC3.el('details');details.append(RC3.el('summary','Исходное наблюдение и изменения'));const list=RC3.el('dl');for(const [k,v] of Object.entries(rev.values)){list.append(RC3.el('dt',k),RC3.el('dd',`${original[k]??'Нет данных'} → ${v??'Нет данных'}`));}details.append(list,RC3.el('p',`Причина: ${rev.reason} · ${rev.author}`));area.append(details);}
    let role=authRoleV38;try{if(!role){const who=await api('/api/auth/whoami');role=who.role;}}catch(e){return;}
    if(role!=='admin'||$('employers-batch').value!==batchId||!$('employer-card').open)return;
    const action=RC3.el('div',null,'rc3-inline-actions');const edit=RC3.el('button','Редактировать рабочую карточку','secondary-button'), archive=RC3.el('button',rev?.archived?'Восстановить из архива':'Удалить из рабочего списка','secondary-button');edit.type=archive.type='button';action.append(edit,archive);area.append(action,RC3.el('p','Рабочая версия не изменяет первичный источник, исторические расчеты и ML. Удаление архивирует карточку, связанные объекты сохраняются.','muted'));
    async function write(values,archived,reason){edit.disabled=archive.disabled=true;try{await api(`/api/working-records/${batchId}/${data.inn}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({values,archived,reason,expected_revision:rev?.revision_id??null})});await loadEmployers();showMessage('Рабочая версия сохранена. Исходные данные не изменены.');}catch(e){area.append(RC3.el('p',e.message,'muted'));}finally{edit.disabled=archive.disabled=false;}}
    archive.addEventListener('click',()=>{if(!confirm(rev?.archived?'Вернуть карточку в рабочий список?':'Архивировать рабочую карточку? Исходный срез сохранится.'))return;const reason=prompt('Причина изменения');if(reason?.trim())write({},!rev?.archived,reason);});
    edit.addEventListener('click',()=>{if(area.querySelector('form'))return;const form=RC3.el('form');form.className='rc3-card-form';const grid=RC3.el('div',null,'form-grid');const fields=[['name','Название'],['region_code','Регион'],['okved_code','ОКВЭД'],['employee_count','Численность'],['employee_year','Отчетный год'],['sme_category','Категория МСП (MICRO/SMALL/MEDIUM)'],['registration_date','Дата регистрации'],['annual_income','Годовой доход'],['income_year','Год дохода']];const inputs={};for(const [k,title] of fields){const l=RC3.el('label',title),i=RC3.el('input');i.value=data[k]??'';i.name=k;if(k==='registration_date')i.type='date';inputs[k]=i;l.append(i);grid.append(l);}const reason=RC3.el('input');reason.required=true;reason.minLength=3;reason.placeholder='Причина изменения';const save=RC3.el('button','Сохранить версию','primary-button');save.type='submit';form.append(grid,reason,save);form.addEventListener('submit',async e=>{e.preventDefault();const values={};for(const [k,i] of Object.entries(inputs)){const v=i.value.trim();let newValue=v===''?null:['employee_count','employee_year','income_year'].includes(k)?Number(v):v;if(newValue!==(data[k]??null))values[k]=newValue;}save.disabled=true;try{await write(values,!!rev?.archived,reason.value);}finally{save.disabled=false;}});area.append(form);});
}
$('employers-show-archived').addEventListener('change',filterEmployers);

$("employer-card-close").addEventListener("click", () => {
    if ($("employer-card").open) $("employer-card").close();
});


// Запуск выбранного метода анализа
async function startAnalysis(method) {
    const batchId = $("analysis-batch").value;

    if (!batchId) {
        showMessage("Сначала загрузи работодателей.", true);
        return;
    }

    const endpoint = method === "RULES"
        ? `/api/batches/${batchId}/segment`
        : `/api/batches/${batchId}/cluster`;

    const buttons = [
        $("run-rules"),
        $("run-kmeans"),
    ];

    buttons.forEach((button) => {
        button.disabled = true;
    });

    try {
        const result = await api(endpoint, {
            method: "POST",
        });

        $("analysis-result").hidden = false;
        $("analysis-result").textContent =
            `Расчет № ${result.run_id} завершен.\n` +
            `Метод: ${result.method}\n` +
            `Всего организаций: ${result.total}`;

        await loadRunsForBatch(
            String(batchId),
            String(result.run_id)
        );

        openPage("results");
    } catch (error) {
        showMessage(error.message, true);
    } finally {
        buttons.forEach((button) => {
            button.disabled = false;
        });
    }
}


// Получение истории расчетов
async function loadRuns() {
    const batchId = $("results-batch").value;
    await loadRunsForBatch(batchId);
}


async function loadRunsForBatch(batchId, preferredRunId = null) {
    const select = $("results-run");
    select.replaceChildren();

    if (!batchId) {
        $("results-content").hidden = true;
        $("results-empty").hidden = false;
        return;
    }

    try {
        const runs = await api(
            `/api/analysis-runs?batch_id=${encodeURIComponent(batchId)}`
        );

        state.runs = runs;

        for (const run of runs) {
            const option = document.createElement("option");
            option.value = String(run.run_id);
            option.textContent =
                `№ ${run.run_id} | ${run.method} | ${run.status}`;

            select.appendChild(option);
        }

        if (preferredRunId) {
            $("results-batch").value = String(batchId);

            const exists = runs.some(
                (run) => String(run.run_id) === preferredRunId
            );

            if (exists) {
                select.value = preferredRunId;
            }
        }

        if (runs.length > 0) {
            await showRunResults();
        } else {
            $("results-content").hidden = true;
            $("results-empty").hidden = false;
        }
    } catch (error) {
        showMessage(error.message, true);
    }
}


// Получение результатов выбранного расчета
async function showRunResults() {
    const runId = $("results-run").value;

    const run = state.runs.find(
        (item) => String(item.run_id) === runId
    );

    if (!run) {
        return;
    }

    try {
        const isRules = run.method === "RULES";

        const url = isRules
            ? `/api/runs/${runId}/results`
            : `/api/runs/${runId}/clusters`;

        const data = await api(url);

        const batch = state.batches.find(
            (item) => item.batch_id === data.batch_id
        );

        $("stat-method").textContent = isRules
            ? "Правила"
            : "K-means";

        $("stat-total").textContent = isRules
            ? data.total
            : data.total_clustered;

        $("stat-date").textContent =
            batch ? batch.snapshot_date : data.snapshot_date;

        $("results-content").hidden = false;
        $("results-empty").hidden = true;

        if (isRules) {
            renderRulesResults(data);
        } else {
            renderClusterResults(data);
        }
    } catch (error) {
        showMessage(error.message, true);
    }
}


// Создаем заголовки таблицы
function fillResultHeaders(headers) {
    const head = $("results-head");
    head.replaceChildren();

    const row = document.createElement("tr");

    for (const title of headers) {
        addCell(row, title, true);
    }

    head.appendChild(row);
}


// Рисуем горизонтальную диаграмму
function renderChart(counts) {
    const container = $("results-chart");
    container.replaceChildren();

    const maximum = Math.max(
        1,
        ...Object.values(counts)
    );

    for (const [label, count] of Object.entries(counts)) {
        const row = document.createElement("div");
        row.className = "chart-row";

        const name = document.createElement("span");
        name.textContent = label;

        const track = document.createElement("div");
        track.className = "chart-track";

        const bar = document.createElement("div");
        bar.className = "chart-bar";
        bar.style.width = `${(count / maximum) * 100}%`;

        const value = document.createElement("strong");
        value.className = "chart-value";
        value.textContent = String(count);

        track.appendChild(bar);
        row.append(name, track, value);
        container.appendChild(row);
    }
}


// Результаты критериальной сегментации
function renderRulesResults(data) {
    const counts = {
        S1: 0,
        S2: 0,
        S3: 0,
        NO_EMPLOYEES: 0,
        MISSING_DATA: 0,
    };

    for (const item of data.results) {
        const category = (
            item.segment_code || item.result_status
        );

        counts[category] = (counts[category] || 0) + 1;
    }

    renderChart(counts);

    fillResultHeaders([
        "ИНН",
        "Организация",
        "Численность",
        "Сегмент",
        "Статус",
        "Объяснение",
    ]);

    fillTable("results-table", data.results, [
        "inn",
        "name",
        "employee_count",
        "segment_code",
        "result_status",
        "explanation",
    ]);

    $("results-summary").textContent =
        `Результатов: ${data.results.length}`;
}


// Результаты K-means
function renderClusterResults(data) {
    const counts = {};

    for (const item of data.results) {
        const label = `Кластер ${item.cluster_number}`;
        counts[label] = (counts[label] || 0) + 1;
    }

    renderChart(counts);

    const columns = [
        ["ИНН", "inn"],
        ["Организация", "name"],
        ["Численность", "employee_count"],
    ];
    if ((data.features || []).includes("organization_age_years")) {
        columns.push(["Возраст, лет", "organization_age_years"]);
    }
    columns.push(["Кластер", "cluster_number"]);
    columns.push(["Расстояние до центра", "distance_to_centroid"]);
    fillResultHeaders(columns.map((item) => item[0]));
    fillTable("results-table", data.results, columns.map((item) => item[1]));

    const excludedCount = Object.values(
        data.excluded || {}
    ).reduce((sum, value) => sum + value, 0);

    $("results-summary").textContent =
        `Включено в расчет: ${data.results.length}. ` +
        `Исключено: ${excludedCount}.` +
        (Array.isArray(data.centers_employee_count_approx)
            ? ` Центры кластеров (примерная численность): ${data.centers_employee_count_approx.join("; ")}.`
            : "");
}


// Аналитика одного сохраненного расчета RULES
const ANALYTICS_SEGMENTS = [
    "S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"
];

function analyticsOption(select, value, label) {
    const item = document.createElement("option");
    item.value = value;
    item.textContent = label;
    select.appendChild(item);
}

function analyticsFillFilter(id, values, allLabel) {
    const select = $(id);
    const old = select.value;
    select.replaceChildren();
    analyticsOption(select, "", allLabel);
    values.forEach((value) => analyticsOption(select, value, value));
    if (values.includes(old)) select.value = old;
}

async function loadAnalyticsRuns() {
    const batchId = $("analytics-batch").value;
    const select = $("analytics-run");
    const old = select.value;
    select.replaceChildren();
    state.analytics = null;
    state.analyticsPage = 1;
    state.analyticsSelected = [];
    $("analytics-content").hidden = true;
    if (!batchId) {
        $("analytics-info").textContent = "Нет доступных загрузок.";
        return;
    }

    try {
        const allRuns = await api(
            `/api/analysis-runs?batch_id=${encodeURIComponent(batchId)}`
        );
        state.analyticsRuns = allRuns.filter(
            (run) => run.method === "RULES" && run.status === "COMPLETED"
        );
        for (const run of state.analyticsRuns) {
            analyticsOption(select, String(run.run_id), `№ ${run.run_id} | RULES`);
        }
        if (state.analyticsRuns.some((run) => String(run.run_id) === old)) {
            select.value = old;
        }
        if (state.analyticsRuns.length) {
            await loadAnalytics();
        } else {
            $("analytics-info").textContent = "Для этой загрузки нет завершенного расчета RULES.";
        }
    } catch (error) {
        showMessage(error.message, true);
    }
}

async function loadAnalytics() {
    const runId = $("analytics-run").value;
    if (!runId) return;
    $("analytics-content").hidden = true;
    $("analytics-info").textContent = "Получаем показатели из PostgreSQL...";
    try {
        state.analyticsPage = 1;
        state.analytics = await api(`/api/runs/${encodeURIComponent(runId)}/analytics`);
        const data = state.analytics;
        analyticsFillFilter("analytics-segment", ANALYTICS_SEGMENTS, "Все сегменты");
        analyticsFillFilter(
            "analytics-region", Object.keys(data.regions).sort(), "Все регионы"
        );
        analyticsFillFilter(
            "analytics-okved", Object.keys(data.okved_classes).sort(), "Все классы"
        );
        $("analytics-info").textContent =
            `Расчет № ${data.run_id} | ${data.source_name} | ${data.snapshot_date}`;
        $("analytics-content").hidden = false;
        renderAnalytics();
        await loadAnalyticsBulkSelections();
    } catch (error) {
        $("analytics-info").textContent = "Не удалось загрузить аналитику.";
        showMessage(error.message, true);
    }
}

function drawAnalyticsChart(id, counts) {
    const container = $(id);
    container.replaceChildren();
    const items = Object.entries(counts);
    const maximum = Math.max(1, ...items.map((item) => item[1]));
    for (const [label, count] of items) {
        const row = document.createElement("div");
        row.className = "chart-row";
        const name = document.createElement("span");
        name.textContent = RC3.label(label);
        const track = document.createElement("div");
        track.className = "chart-track";
        const bar = document.createElement("div");
        bar.className = "chart-bar";
        bar.style.width = `${100 * count / maximum}%`;
        const value = document.createElement("strong");
        value.className = "chart-value";
        value.textContent = String(count);
        track.appendChild(bar);
        row.append(name, track, value);
        container.appendChild(row);
    }
}

function renderAnalytics() {
    const data = state.analytics;
    if (!data) return;
    const segment = $("analytics-segment").value;
    const region = $("analytics-region").value;
    const okved = $("analytics-okved").value;

    const selected = data.employers.filter((item) =>
        (!segment || item.segment === segment) &&
        (!region || (item.region_code || "Не указан") === region) &&
        (!okved || (item.okved_class || "Не указан") === okved)
    );

    state.analyticsSelected = selected;
    invalidateBulkPreview();

    const segments = Object.fromEntries(ANALYTICS_SEGMENTS.map((s) => [s, 0]));
    const regions = {};
    const activities = {};
    const categories = {};
    const matrix = {};
    const positive = [];

    for (const item of selected) {
        segments[item.segment] = (segments[item.segment] || 0) + 1;
        const r = item.region_code || "Не указан";
        const o = item.okved_class || "Не указан";
        const c = item.sme_category || "Не указана";
        regions[r] = (regions[r] || 0) + 1;
        activities[o] = (activities[o] || 0) + 1;
        categories[c] = (categories[c] || 0) + 1;
        if (!matrix[c]) matrix[c] = Object.fromEntries(ANALYTICS_SEGMENTS.map((s) => [s, 0]));
        matrix[c][item.segment] += 1;
        if (typeof item.employee_count === "number" && item.employee_count > 0) {
            positive.push(item.employee_count);
        }
    }

    positive.sort((a, b) => a - b);
    const middle = Math.floor(positive.length / 2);
    const median = positive.length % 2
        ? positive[middle]
        : (positive[middle - 1] + positive[middle]) / 2;
    const mean = positive.length
        ? positive.reduce((a, b) => a + b, 0) / positive.length
        : null;
    $("analytics-total").textContent = String(data.total);
    $("analytics-filtered").textContent = String(selected.length);
    $("analytics-mean").textContent = mean === null ? "Нет данных" : mean.toFixed(2);
    $("analytics-median").textContent = positive.length ? String(median) : "Нет данных";

    const top = (counts) => {const rows=Object.entries(counts).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));const other=rows.slice(10).reduce((a,r)=>a+r[1],0);return Object.fromEntries([...rows.slice(0,10),...(other?[["Остальные",other]]:[])]);};
    drawAnalyticsChart("analytics-segment-chart", segments);
    drawAnalyticsChart("analytics-region-chart", top(regions));
    drawAnalyticsChart("analytics-okved-chart", top(activities));
    drawAnalyticsChart("analytics-category-chart", categories);
    const workers=Object.fromEntries(ANALYTICS_SEGMENTS.map(s=>[s,0]));for(const row of selected)if(row.employee_count>0)workers[row.segment]+=row.employee_count;
    RC3.put('rc3-workers',RC3.bars('Суммарная положительная численность по сегментам',Object.entries(workers).map(([name,value])=>({name,value,text:RC3.fmt(value,0)+' чел.'})),Math.max(1,...Object.values(workers))),$('analytics-matrix').closest('.table-wrap'));

    const body = $("analytics-matrix");
    body.replaceChildren();
    for (const category of Object.keys(matrix).sort()) {
        const row = document.createElement("tr");
        addCell(row, category);
        for (const s of ANALYTICS_SEGMENTS) addCell(row, matrix[category][s]);
        body.appendChild(row);
    }

    renderAnalyticsPage();
}

// Отображение одной страницы без пересчета аналитических показателей.
function renderAnalyticsPage() {
    const selected = state.analyticsSelected;
    const pageSize = state.analyticsPageSize;
    const pages = Math.max(1, Math.ceil(selected.length / pageSize));
    state.analyticsPage = Math.min(Math.max(1, state.analyticsPage), pages);

    const start = (state.analyticsPage - 1) * pageSize;
    const visible = selected.slice(start, start + pageSize);

    fillTable("analytics-table", visible, [
        "inn", "name", "employee_count", "segment",
        "sme_category", "region_code", "okved_code"
    ]);

    const first = visible.length ? start + 1 : 0;
    const last = start + visible.length;
    $("analytics-list-info").textContent =
        `Найдено ${selected.length}. Показано ${first}–${last}.`;
    $("analytics-page-info").textContent =
        `Страница ${state.analyticsPage} из ${pages}`;
    $("analytics-page-prev").disabled = state.analyticsPage <= 1;
    $("analytics-page-next").disabled = state.analyticsPage >= pages;
    $("analytics-export").disabled = selected.length === 0;
}

// CSV формируется из всей отфильтрованной выборки, а не из текущей страницы.
function csvField(value) {
    let text = value === null || value === undefined ? "" : String(value);
    // Предотвращаем выполнение значений из внешних данных как формул таблиц.
    if (/^\s*[=+@-]/.test(text) || /^[\t\r]/.test(text)) {
        text = "'" + text;
    }
    return '"' + text.replace(/"/g, '""') + '"';
}

function exportAnalyticsCsv() {
    const data = state.analytics;
    if (!data || state.analyticsSelected.length === 0) return;

    const fields = [
        ["ИНН", "inn"],
        ["Наименование", "name"],
        ["Численность", "employee_count"],
        ["Отчетный год", "employee_year"],
        ["Сегмент", "segment"],
        ["Категория МСП", "sme_category"],
        ["Код региона", "region_code"],
        ["ОКВЭД", "okved_code"],
    ];

    const lines = [
        fields.map(([header]) => csvField(header)).join(";"),
        ...state.analyticsSelected.map((row) =>
            fields.map(([, key]) => csvField(row[key])).join(";")
        ),
    ];

    // BOM для корректного открытия кириллицы в Excel.
    const blob = new Blob(["\uFEFF", lines.join("\r\n") + "\r\n"], {
        type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `employers_run_${data.run_id}_filtered.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);

}

// Подключаем действия пользователя
document.querySelectorAll(".nav-button").forEach((button) => {
    button.addEventListener("click", () => {
        openPage(button.dataset.page);
    });
});

document.querySelectorAll('.workflow-link').forEach(button => {
    button.addEventListener('click',()=>openPage(button.dataset.target));
});

$("upload-form").addEventListener("submit", uploadFile);

$("refresh-batches").addEventListener("click", async () => {
    try {
        await loadBatches();
        showMessage("Список загрузок обновлен.");
    } catch (error) {
        showMessage(error.message, true);
    }
});

$("employers-batch").addEventListener(
    "change",
    loadEmployers
);

$("employers-search").addEventListener(
    "input",
    filterEmployers
);

$("run-rules").addEventListener("click", () => {
    startAnalysis("RULES");
});

$("run-kmeans").addEventListener("click", () => {
    startAnalysis("KMEANS");
});

$("results-batch").addEventListener(
    "change",
    loadRuns
);

$("results-run").addEventListener(
    "change",
    showRunResults
);


$("analytics-batch").addEventListener("change", loadAnalyticsRuns);
$("analytics-run").addEventListener("change", loadAnalytics);
for (const id of ["analytics-segment", "analytics-region", "analytics-okved"]) {
    $(id).addEventListener("change", () => {
        state.analyticsPage = 1;
        renderAnalytics();
    });
}

$("analytics-page-size").addEventListener("change", () => {
    state.analyticsPageSize = Number($("analytics-page-size").value);
    state.analyticsPage = 1;
    renderAnalyticsPage();
});
$("analytics-page-prev").addEventListener("click", () => {
    if (state.analyticsPage > 1) {
        state.analyticsPage--;
        renderAnalyticsPage();
    }
});
$("analytics-page-next").addEventListener("click", () => {
    state.analyticsPage++;
    renderAnalyticsPage();
});
$("analytics-export").addEventListener("click", exportAnalyticsCsv);

// Получение сохраненных профилей групп
async function loadProfileRuns() {
    const batchId = $("profiles-batch").value;
    const select = $("profiles-run");
    const old = select.value;
    select.replaceChildren();
    $("profiles-content").hidden = true;
    if (!batchId) {
        $("profiles-info").textContent = "Нет доступных загрузок.";
        return;
    }
    try {
        const runs = await api(`/api/analysis-runs?batch_id=${encodeURIComponent(batchId)}`);
        const completed = runs.filter(item => item.method === "RULES" && item.status === "COMPLETED");
        completed.forEach(item => analyticsOption(select, String(item.run_id), `№ ${item.run_id} | RULES`));
        if (completed.some(item => String(item.run_id) === old)) select.value = old;
        if (completed.length) await loadProfiles();
        else $("profiles-info").textContent = "Для загрузки нет завершенного расчета RULES.";
    } catch (error) {
        $("profiles-info").textContent = "Не удалось получить расчеты.";
        showMessage(error.message, true);
    }
}

function profileText(value) {
    return value === null || value === undefined ? "Нет данных" : String(value);
}

function profileTop(items) {
    return items.length ? items.map(item => `${item.code} (${item.count})`).join(", ") : "Нет данных";
}

function renderProfiles(data) {
    fillTable("profiles-table", data.profiles.map(p => ({
        segment: p.segment,
        count: p.count,
        share: p.share_percent.toFixed(2),
        mean: profileText(p.mean_positive_headcount),
        median: profileText(p.median_positive_headcount),
        regions: `${p.known_region} из ${p.count}`,
        okved: `${p.known_okved} из ${p.count}`,
    })), ["segment", "count", "share", "mean", "median", "regions", "okved"]);

    const container = $("profiles-details");
    container.replaceChildren();
    for (const p of data.profiles) {
        const section = document.createElement("section");
        section.className = "profile-summary-card";
        const heading = document.createElement("h3");
        heading.textContent = `${p.segment} · ${p.count} организаций`;
        section.appendChild(heading);
        const categories = Object.entries(p.sme_categories)
            .map(([name, count]) => `${name}: ${count}`).join(", ") || "Нет данных";
        for (const [title, value] of [
            ["Категории МСП", categories],
            ["Суммарная известная численность",p.segment==="MISSING_DATA"?"Нет сведений":`${p.total_positive_headcount ?? 0} чел.`],
            ["Численность (минимум–максимум, положительные)",
             p.segment==="NO_EMPLOYEES"?"0 сотрудников":p.min_positive_headcount === null ? "Нет данных" :
             `${p.min_positive_headcount}–${p.max_positive_headcount}`],
            ["Пять наиболее частых регионов", profileTop(p.top_regions)],
            ["Пять наиболее частых классов ОКВЭД", profileTop(p.top_okved_classes)],
        ]) {
            const paragraph = document.createElement("p");
            paragraph.textContent = `${title}: ${value}`;
            section.appendChild(paragraph);
        }
        container.appendChild(section);
    }
}

async function loadProfiles() {
    const runId = $("profiles-run").value;
    if (!runId) return;
    $("profiles-content").hidden = true;
    $("profiles-info").textContent = "Загружаем профили групп...";
    try {
        const data = await api(`/api/runs/${encodeURIComponent(runId)}/profiles`);
        state.profiles = data;
        renderProfiles(data);
        $("profiles-info").textContent =
            `Расчет № ${data.run_id} | ${data.source_name} | ${data.snapshot_date} | ${data.total} организаций`;
        $("profiles-content").hidden = false;
    } catch (error) {
        $("profiles-info").textContent = "Не удалось загрузить профили.";
        showMessage(error.message, true);
    }
}

$("profiles-batch").addEventListener("change", loadProfileRuns);
$("profiles-run").addEventListener("change", loadProfiles);


// Подборки хранятся на сервере, а не в памяти браузера.
async function loadSelectionRuns() {
    const batch = $("selection-batch").value;
    const select = $("selection-run");
    select.replaceChildren();
    if (!batch) return;
    try {
        const runs = await api(`/api/analysis-runs?batch_id=${encodeURIComponent(batch)}`);
        for (const run of runs.filter(r => r.method === "RULES" && r.status === "COMPLETED")) {
            const option = document.createElement("option");
            option.value = String(run.run_id);
            option.textContent = `№ ${run.run_id} | RULES`;
            select.appendChild(option);
        }
    } catch (error) {
        showMessage(error.message, true);
    }
}

async function loadSelections(preferredId = null) {
    try {
        state.selections = await api("/api/selections");
        const select = $("selection-current");
        const prior = preferredId || select.value;
        select.replaceChildren();
        for (const item of state.selections) {
            const option = document.createElement("option");
            option.value = String(item.selection_id);
            option.textContent = `№ ${item.selection_id} | ${item.title} | ${item.scenario} | ${item.count}`;
            select.appendChild(option);
        }
        if (state.selections.some(item => String(item.selection_id) === String(prior))) {
            select.value = String(prior);
        }
        await displaySelection();
        if (state.analytics) await loadAnalyticsBulkSelections();
    } catch (error) {
        showMessage(error.message, true);
    }
}

async function displaySelection() {
    const id = $("selection-current").value;
    const tbody = $("selection-items");
    tbody.replaceChildren();
    if (!id) {
        $("selection-context").textContent = "Подборок пока нет. Создайте первую.";
        $("selection-export").disabled = true;
        return;
    }
    try {
        const data = await api(`/api/selections/${encodeURIComponent(id)}`);
        if ($("selection-current").value !== id) return;
        $("selection-export").disabled = false;
        $("selection-context").textContent =
            `Подборка № ${data.selection_id} | загрузка № ${data.batch_id} | ` +
            `расчет № ${data.run_id} | ${data.scenario} | ${data.count} организаций`;
        for (const item of data.employers) {
            const row = document.createElement("tr");
            for (const field of [
                "inn", "name", "employee_count", "segment",
                "sme_category", "region_code", "okved_code"
            ]) addCell(row, item[field]);
            const action = document.createElement("td");
            const button = document.createElement("button");
            button.type = "button";
            button.className = "secondary-button";
            button.textContent = "Убрать";
            button.addEventListener("click", () => removeSelectionEmployer(item.inn, id));
            action.appendChild(button);
            row.appendChild(action);
            tbody.appendChild(row);
        }
    } catch (error) {
        showMessage(error.message, true);
    }
}

async function removeSelectionEmployer(inn, selectionId) {
    try {
        await api(`/api/selections/${encodeURIComponent(selectionId)}/employers/${encodeURIComponent(inn)}`, {
            method: "DELETE"
        });
        await loadSelections(selectionId);
        showMessage(`ИНН ${inn} исключен из подборки.`);
    } catch (error) {
        showMessage(error.message, true);
    }
}

$("selection-batch").addEventListener("change", loadSelectionRuns);
$("selection-current").addEventListener("change", displaySelection);
$("selection-refresh").addEventListener("click", () => loadSelections());
$("selection-create-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
        const data = await api("/api/selections", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                batch_id: Number($("selection-batch").value),
                run_id: Number($("selection-run").value),
                scenario: $("selection-scenario").value,
                title: $("selection-title").value.trim()
            })
        });
        $("selection-title").value = "";
        await loadSelections(data.selection_id);
        showMessage("Подборка сохранена в PostgreSQL.");
    } catch (error) {
        showMessage(error.message, true);
    }
});
$("selection-add-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = $("selection-current").value;
    if (!id) return showMessage("Сначала создайте или выберите подборку.", true);
    try {
        const data = await api(`/api/selections/${encodeURIComponent(id)}/employers`, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({inn: $("selection-inn").value.trim()})
        });
        await loadSelections(id);
        showMessage(data.added ? "Организация добавлена." : "Организация уже в подборке.");
    } catch (error) {
        showMessage(error.message, true);
    }
});
$("selection-export").addEventListener("click", async () => {
    const id = $("selection-current").value;
    if (!id) {
        showMessage("Сначала выберите подборку.", true);
        return;
    }
    const button = $("selection-export");
    button.disabled = true;
    try {
        const headers = new Headers();
        if (authHeaderV38) headers.set("Authorization", authHeaderV38);
        const response = await fetch(`/api/selections/${encodeURIComponent(id)}/export`, {
            method: "GET", headers, cache: "no-store"
        });
        if (response.status === 401) showLoginV38();
        if (!response.ok) {
            let detail = `Ошибка экспорта (HTTP ${response.status}).`;
            try {
                const error = await response.json();
                if (typeof error.detail === "string") detail = error.detail;
            } catch (_) { /* Сервер мог вернуть не JSON. */ }
            throw new Error(detail);
        }
        const blob = await response.blob();
        const objectUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = `selection_${id}.csv`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
        showMessage(`Экспорт подборки № ${id} подготовлен.`);
    } catch (error) {
        showMessage(error.message || "Не удалось скачать CSV.", true);
    } finally {
        button.disabled = false;
    }
});


// Массовое добавление, фильтры повторно проверяются на сервере.
function analyticsBulkRequest() {
    const get = (id) => $(id).value || null;
    return {
        segment: get("analytics-segment"),
        region_code: get("analytics-region"),
        okved_class: get("analytics-okved"),
    };
}

function bulkSignature() {
    return JSON.stringify({
        selection_id: $("analytics-bulk-selection").value,
        run_id: $("analytics-run").value,
        filters: analyticsBulkRequest(),
    });
}

function invalidateBulkPreview() {
    state.bulkPreviewSignature = null;
    $("analytics-bulk-add").disabled = true;
    $("analytics-bulk-status").textContent =
        "Выберите подборку и проверьте состав после изменения фильтров.";
}

async function loadAnalyticsBulkSelections() {
    const select = $("analytics-bulk-selection");
    const old = select.value;
    select.replaceChildren();
    invalidateBulkPreview();
    if (!state.analytics) return;
    try {
        const selections = await api("/api/selections");
        const matching = selections.filter(item =>
            Number(item.batch_id) === Number(state.analytics.batch_id) &&
            Number(item.run_id) === Number(state.analytics.run_id)
        );
        for (const item of matching) {
            analyticsOption(select, String(item.selection_id),
                `№ ${item.selection_id} | ${item.title} (${item.scenario})`);
        }
        if (matching.some(item => String(item.selection_id) === old)) select.value = old;
        if (!matching.length) $("analytics-bulk-status").textContent =
            "Для этого расчета нет подборок. Создайте ее в разделе «Рабочие подборки».";
    } catch (error) {
        showMessage(error.message, true);
    }
}

async function submitBulk(preview) {
    const id = $("analytics-bulk-selection").value;
    const filters = analyticsBulkRequest();
    if (!id) return showMessage("Выберите подборку для текущего расчета.", true);
    if (!Object.values(filters).some(Boolean)) {
        return showMessage("Установите хотя бы один фильтр перед добавлением.", true);
    }
    const signature = bulkSignature();
    if (!preview && state.bulkPreviewSignature !== signature) {
        return showMessage("Сначала проверьте состав найденных работодателей.", true);
    }
    const button = $(preview ? "analytics-bulk-preview" : "analytics-bulk-add");
    button.disabled = true;
    try {
        const result = await api(`/api/selections/${encodeURIComponent(id)}/bulk-add`, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({...filters, preview}),
        });
        if (bulkSignature() !== signature) return;
        if (preview) {
            state.bulkPreviewSignature = signature;
            $("analytics-bulk-add").disabled = result.matched === 0;
            $("analytics-bulk-status").textContent =
                `Совпадений ${result.matched}. Уже в подборке ${result.already_selected}. ` +
                `Новых ${result.matched - result.already_selected}.`;
        } else {
            invalidateBulkPreview();
            $("analytics-bulk-status").textContent =
                `Добавлено ${result.added}, совпало ${result.matched}, ` +
                `уже было ${result.already_selected}.`;
            showMessage("Подборка обновлена в PostgreSQL.");
        }
    } catch (error) {
        invalidateBulkPreview();
        showMessage(error.message, true);
    } finally {
        if (preview) button.disabled = false;
    }
}

$("analytics-bulk-selection").addEventListener("change", invalidateBulkPreview);
$("analytics-bulk-preview").addEventListener("click", () => submitBulk(true));
$("analytics-bulk-add").addEventListener("click", () => submitBulk(false));


// Целевой B2B-отбор. Сервер повторно применяет все критерии к сохраненным наблюдениям.
function b2bCriteria() {
    const valueOrNull = (id) => $(id).value.trim() || null;
    const numberOrNull = (id) => $(id).value.trim() === "" ? null : Number($(id).value);
    return {
        segment: valueOrNull("b2b-segment"),
        category: valueOrNull("b2b-category"),
        min_employees: numberOrNull("b2b-min"),
        max_employees: numberOrNull("b2b-max"),
        region_code: valueOrNull("b2b-region"),
        okved_class: valueOrNull("b2b-okved"),
    };
}

function b2bSignature() {
    return JSON.stringify({id: $("b2b-selection").value, criteria: b2bCriteria()});
}

function invalidateB2B() {
    state.b2bPreviewSignature = null;
    $("b2b-save").disabled = true;
    $("b2b-status").textContent = "Критерии изменены. Проверьте состав заново.";
    $("b2b-examples").replaceChildren();
}

async function loadB2BSelections() {
    const select = $("b2b-selection");
    const previous = select.value;
    invalidateB2B();
    select.replaceChildren();
    try {
        const data = await api("/api/selections");
        const items = data.filter(item => item.scenario === "B2B");
        for (const item of items) {
            const option = document.createElement("option");
            option.value = String(item.selection_id);
            option.textContent = `№ ${item.selection_id} | ${item.title} | загрузка ${item.batch_id} | расчет ${item.run_id}`;
            select.appendChild(option);
        }
        if (items.some(item => String(item.selection_id) === previous)) select.value = previous;
        if (!items.length) $("b2b-status").textContent = "Создайте подборку с направлением B2B в разделе «Рабочие подборки».";
    } catch (error) {
        showMessage(error.message, true);
    }
}

async function submitB2B(preview) {
    const id = $("b2b-selection").value;
    if (!id) return showMessage("Выберите подборку B2B.", true);
    const filters = b2bCriteria();
    if (!Object.values(filters).some(value => value !== null)) {
        return showMessage("Укажите хотя бы один критерий отбора.", true);
    }
    const signature = b2bSignature();
    if (!preview && state.b2bPreviewSignature !== signature) {
        return showMessage("Перед сохранением проверьте состав.", true);
    }
    const button = $(preview ? "b2b-preview" : "b2b-save");
    button.disabled = true;
    try {
        const data = await api(`/api/selections/${encodeURIComponent(id)}/b2b-target`, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({...filters, preview}),
        });
        if (signature !== b2bSignature()) return;
        if (preview) {
            state.b2bPreviewSignature = signature;
            $("b2b-save").disabled = data.matched === 0;
            const tbody = $("b2b-examples");
            tbody.replaceChildren();
            for (const item of data.examples) {
                const row = document.createElement("tr");
                for (const field of ["inn", "name", "employee_count", "sme_category", "region_code", "okved_code", "segment"]) {
                    addCell(row, item[field]);
                }
                tbody.appendChild(row);
            }
        } else {
            state.b2bPreviewSignature = null;
            $("b2b-save").disabled = true;
            showMessage(`Сохранено ${data.added} новых организаций в B2B-подборке.`);
        }
        $("b2b-status").textContent = `Совпадений ${data.matched}. Уже сохранено ${data.already_selected}. ` +
            (preview ? `Новых ${data.matched - data.already_selected}.` : `Добавлено ${data.added}.`);
    } catch (error) {
        invalidateB2B();
        showMessage(error.message, true);
    } finally {
        if (preview) button.disabled = false;
    }
}

$("b2b-form").addEventListener("submit", (event) => {
    event.preventDefault();
    submitB2B(true);
});
$("b2b-save").addEventListener("click", () => submitB2B(false));
$("b2b-selection").addEventListener("change", invalidateB2B);
for (const id of ["b2b-segment", "b2b-category", "b2b-min", "b2b-max", "b2b-region", "b2b-okved"]) {
    $(id).addEventListener("input", invalidateB2B);
    $(id).addEventListener("change", invalidateB2B);
}


// Направление «Зарплатные проекты». Веб-интерфейс не вычисляет показатель,
// а отображает агрегаты, полученные по исходным наблюдениям с сервера.
function payrollCriteria() {
    const valueOrNull = id => $(id).value.trim() || null;
    const numberOrNull = id => $(id).value.trim() === "" ? null : Number($(id).value);
    return {
        segment: valueOrNull("payroll-segment"),
        category: valueOrNull("payroll-category"),
        min_employees: numberOrNull("payroll-min"),
        max_employees: numberOrNull("payroll-max"),
        region_code: valueOrNull("payroll-region"),
        okved_class: valueOrNull("payroll-okved"),
    };
}

function payrollSignature() {
    return JSON.stringify({id: $("payroll-selection").value, criteria: payrollCriteria()});
}

function invalidatePayroll() {
    state.payrollPreviewSignature = null;
    $("payroll-save").disabled = true;
    $("payroll-examples").replaceChildren();
    for (const id of ["payroll-matched", "payroll-known", "payroll-positive", "payroll-zero", "payroll-missing"]) {
        $(id).textContent = "—";
    }
    $("payroll-status").textContent = "Критерии изменены. Выполните расчет заново.";
}

async function loadPayrollSelections() {
    const select = $("payroll-selection");
    const previous = select.value;
    invalidatePayroll();
    select.replaceChildren();
    try {
        const data = await api("/api/selections");
        const items = data.filter(item => item.scenario === "PAYROLL");
        for (const item of items) {
            const option = document.createElement("option");
            option.value = String(item.selection_id);
            option.textContent = `№ ${item.selection_id} | ${item.title} | загрузка ${item.batch_id} | расчет ${item.run_id}`;
            select.appendChild(option);
        }
        if (items.some(item => String(item.selection_id) === previous)) select.value = previous;
        if (!items.length) $("payroll-status").textContent = "Создайте подборку направления «Зарплатные проекты».";
    } catch (error) { showMessage(error.message, true); }
}

async function submitPayroll(preview) {
    const id = $("payroll-selection").value;
    if (!id) return showMessage("Выберите подборку зарплатного проекта.", true);
    const criteria = payrollCriteria();
    if (!Object.values(criteria).some(value => value !== null)) {
        return showMessage("Укажите хотя бы один критерий отбора.", true);
    }
    const signature = payrollSignature();
    if (!preview && state.payrollPreviewSignature !== signature) {
        return showMessage("Перед сохранением проверьте состав.", true);
    }
    const button = $(preview ? "payroll-preview" : "payroll-save");
    button.disabled = true;
    try {
        const data = await api(`/api/selections/${encodeURIComponent(id)}/payroll-target`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({...criteria, preview}),
        });
        if (signature !== payrollSignature()) return;
        $("payroll-matched").textContent = String(data.matched);
        $("payroll-known").textContent = Number(data.known_employees).toLocaleString("ru-RU");
        $("payroll-positive").textContent = String(data.with_positive_count);
        $("payroll-zero").textContent = String(data.no_employees);
        $("payroll-missing").textContent = String(data.missing_data);
        $("payroll-status").textContent = `Совпадений ${data.matched}. Уже сохранено ${data.already_selected}. ` +
            (preview ? `Новых ${data.matched - data.already_selected}.` : `Добавлено ${data.added}.`);
        if (preview) {
            state.payrollPreviewSignature = signature;
            $("payroll-save").disabled = data.matched - data.already_selected <= 0;
            const tbody = $("payroll-examples");
            tbody.replaceChildren();
            for (const item of data.examples) {
                const row = document.createElement("tr");
                for (const field of ["inn", "name", "employee_count", "sme_category", "region_code", "okved_code", "segment"]) {
                    addCell(row, item[field]);
                }
                tbody.appendChild(row);
            }
        } else {
            state.payrollPreviewSignature = null;
            $("payroll-save").disabled = true;
            showMessage(`Добавлено ${data.added} организаций в подборку зарплатного проекта.`);
        }
    } catch (error) {
        invalidatePayroll();
        showMessage(error.message, true);
    } finally {
        if (preview) button.disabled = false;
    }
}

$("payroll-form").addEventListener("submit", event => {
    event.preventDefault();
    submitPayroll(true);
});
$("payroll-save").addEventListener("click", () => submitPayroll(false));
$("payroll-selection").addEventListener("change", invalidatePayroll);
for (const id of ["payroll-segment", "payroll-category", "payroll-min", "payroll-max", "payroll-region", "payroll-okved"]) {
    $(id).addEventListener("input", invalidatePayroll);
    $(id).addEventListener("change", invalidatePayroll);
}


// Сравнение сохраненных подборок. Одна загрузка и один расчет обязательны.
async function loadComparisonSelections() {
    const first = $("comparison-first");
    const second = $("comparison-second");
    const oldFirst = first.value;
    const oldSecond = second.value;
    $("comparison-output").hidden = true;
    first.replaceChildren();
    second.replaceChildren();
    try {
        const items = await api("/api/selections");
        for (const item of items) {
            const label = `№ ${item.selection_id} | ${item.title} | ${item.scenario} | ` +
                `загрузка ${item.batch_id} | расчет ${item.run_id}`;
            for (const select of [first, second]) {
                const option = document.createElement("option");
                option.value = String(item.selection_id);
                option.textContent = label;
                select.appendChild(option);
            }
        }
        if (items.some(i => String(i.selection_id) === oldFirst)) first.value = oldFirst;
        if (items.some(i => String(i.selection_id) === oldSecond)) second.value = oldSecond;
        else if (items.length > 1) second.selectedIndex = 1;
        $("comparison-status").textContent = items.length < 2 ?
            "Для сравнения нужны минимум две сохраненные подборки." :
            "Выберите две подборки одной загрузки и расчета.";
    } catch (error) {
        showMessage(error.message, true);
    }
}

function renderComparisonRows(bodyId, rows) {
    const body = $(bodyId);
    body.replaceChildren();
    for (const values of rows) {
        const tr = document.createElement("tr");
        for (const value of values) addCell(tr, value);
        body.appendChild(tr);
    }
}

$("comparison-calculate").addEventListener("click", async () => {
    const first = $("comparison-first").value;
    const second = $("comparison-second").value;
    $("comparison-output").hidden = true;
    if (!first || !second || first === second) {
        return showMessage("Выберите две разные подборки.", true);
    }
    try {
        const data = await api(`/api/comparison/selections?first_id=${encodeURIComponent(first)}` +
            `&second_id=${encodeURIComponent(second)}`);
        if ($("comparison-first").value !== first || $("comparison-second").value !== second) return;
        $("comparison-status").textContent = `Загрузка № ${data.batch_id}, расчет № ${data.run_id}.`;
        $("comparison-common").textContent = String(data.intersection);
        $("comparison-union").textContent = String(data.union);
        $("comparison-jaccard").textContent = data.jaccard_percent === null ?
            "Нет данных" : `${data.jaccard_percent}%`;
        $("comparison-first-title").textContent = `№ ${data.first.selection_id} | ${data.first.title}`;
        $("comparison-second-title").textContent = `№ ${data.second.selection_id} | ${data.second.title}`;
        const a = data.first;
        const b = data.second;
        const show = value => value === null ? "Нет данных" : value;
        renderComparisonRows("comparison-metrics", [
            ["Направление", a.scenario, b.scenario],
            ["Работодателей", a.total, b.total],
            ["Известная положительная численность, чел.", a.known_employees, b.known_employees],
            ["Организаций с положительной численностью", a.with_positive_count, b.with_positive_count],
            ["Средняя положительная численность", show(a.average_positive), show(b.average_positive)],
            ["Регион указан", a.with_region, b.with_region],
            ["ОКВЭД указан", a.with_okved, b.with_okved],
            ["NO_EMPLOYEES", a.no_employees, b.no_employees],
            ["MISSING_DATA", a.missing_data, b.missing_data],
        ]);
        renderComparisonRows("comparison-segments", [
            "S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"
        ].map(code => [code, a.segments[code], b.segments[code]]));
        RC3.put("rc3-overlap", RC3.overlap(data), $("comparison-metrics").closest(".card"));
        $("comparison-output").hidden = false;
    } catch (error) {
        showMessage(error.message, true);
    }
});
for (const id of ["comparison-first", "comparison-second"]) {
    $(id).addEventListener("change", () => {$("comparison-output").hidden = true;});
}

// Первая загрузка страницы
async function initialize() {
    try {
        await loadBatches();
        await loadSelectionRuns();
    } catch (error) {
        showMessage(
            "Не удалось получить данные: " + error.message,
            true
        );
    }
}

async function startV38() {
    try {
        const response = await fetch('/api/health', {cache:'no-store'});
        if (response.status === 401) { showLoginV38(); return; }
        await initialize();
    } catch (error) { showMessage('Ошибка подключения: ' + error.message, true); }
}
$('auth-v38-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const user = $('auth-v38-username').value.trim();
    const password = $('auth-v38-password').value;
    const candidate = basicHeaderV38(user, password);
    $('auth-v38-password').value = '';
    try {
        const response = await fetch('/api/health', {headers:{Authorization:candidate}, cache:'no-store'});
        if (!response.ok) throw new Error('Неверные учетные данные или сервер недоступен.');
        const detail = await fetch('/api/auth/whoami', {headers:{Authorization:candidate}, cache:'no-store'});
        if (!detail.ok) throw new Error('Не удалось определить права пользователя.');
        const data = await detail.json();
        authHeaderV38 = candidate;
        authRoleV38 = data.role;
        $('auth-v38-status').textContent = '';
        $('auth-v38-tools').hidden = false;
        $('auth-v38-active').hidden = false;
        $('auth-v38-active').textContent = `Пользователь ${data.username}, роль ${data.role === 'admin' ? 'Администратор' : 'Аналитик'}`;
        hideLoginV38();
        await initialize();
    } catch (error) { $('auth-v38-status').textContent = error.message; }
});
$('auth-v38-logout').addEventListener('click', () => {
    authHeaderV38 = null; authRoleV38 = null;
    $('auth-v38-tools').hidden = true;
    $('auth-v38-active').hidden = true;
    window.location.reload();
});
startV38();

// Экспериментальная проверка K-means, не смешивается с обычным запуском.
let mlExperimentRun = null;
function mlNumber(value) { return value === null || value === undefined ? "Нет данных" : String(value); }
function mlRows(body, rows) {
    const target = $(body);
    target.replaceChildren();
    for (const values of rows) {
        const tr = document.createElement("tr");
        for (const value of values) addCell(tr, mlNumber(value));
        target.appendChild(tr);
    }
}
$("run-ml-experiment").addEventListener("click", async () => {
    const batch = $("analysis-batch").value;
    if (!batch) return showMessage("Сначала выбери загрузку.", true);
    const button = $("run-ml-experiment");
    button.disabled = true;
    $("ml-experiment-output").hidden = true;
    $("ml-experiment-status").textContent = "Выполняется эксперимент...";
    try {
        const result = await api(`/api/batches/${batch}/ml-experiment`, {method:"POST"});
        mlExperimentRun = result.run_id;
        $("ml-experiment-status").textContent = `Эксперимент № ${result.run_id}. Обработано ${result.included} организаций. Центры: ${result.centers_employee_count_approx.join(", ")}.`;
        mlRows("ml-experiment-metrics", [
            ["Обучающая", result.train.n, result.train.silhouette, result.train.inertia_per_observation],
            ["Отложенная", result.test.n, result.test.silhouette, result.test.inertia_per_observation],
        ]);
        mlRows("ml-experiment-candidates", result.k_comparison.map(row => [
            row.k, row.train_silhouette, row.test_silhouette,
            row.train_inertia_per_observation, row.test_inertia_per_observation,
        ]));
        const target = $("ml-target-batch");
        target.replaceChildren();
        for (const item of state.batches) {
            if (String(item.batch_id) === String(batch)) continue;
            const option = document.createElement("option");
            option.value = String(item.batch_id);
            option.textContent = `№ ${item.batch_id} | ${item.source_name}`;
            target.appendChild(option);
        }
        const ks=result.k_comparison;
        RC3.put('rc3-silhouette',RC3.line('Коэффициент силуэта',ks.map(x=>x.k),[{name:'Обучение',values:ks.map(x=>x.train_silhouette)},{name:'Тест',values:ks.map(x=>x.test_silhouette)}],1),$('ml-experiment-candidates').closest('.table-wrap'));
        RC3.put('rc3-elbow',RC3.line('Метод локтя · инерция на наблюдение',ks.map(x=>x.k),[{name:'Обучение',values:ks.map(x=>x.train_inertia_per_observation)},{name:'Тест',values:ks.map(x=>x.test_inertia_per_observation)}]),$('ml-experiment-candidates').closest('.table-wrap'));
        $("ml-experiment-output").hidden = false;
    } catch (error) {
        $("ml-experiment-status").textContent = "Ошибка проверки.";
        showMessage(error.message, true);
    } finally { button.disabled = false; }
});
$("ml-predict").addEventListener("click", async () => {
    if (!mlExperimentRun) return;
    const raw = $("ml-predict-counts").value.split(",").map(s => s.trim());
    const counts = raw.map(Number);
    if (!counts.length || counts.some((n, i) => !raw[i] || !Number.isSafeInteger(n) || n < 1)) {
        return showMessage("Введи положительные целые значения численности через запятую.", true);
    }
    try {
        const result = await api(`/api/ml-experiments/${mlExperimentRun}/predict`, {
            method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({counts}),
        });
        $("ml-predict-result").textContent = result.results.map(r =>
            `${r.employee_count} чел. → кластер ${r.cluster}`).join("; ");
    } catch (error) { showMessage(error.message, true); }
});
$("ml-predict-batch").addEventListener("click", async () => {
    if (!mlExperimentRun || !$("ml-target-batch").value) {
        return showMessage("Для проверки нужна другая завершенная загрузка.", true);
    }
    try {
        const result = await api(`/api/ml-experiments/${mlExperimentRun}/target-batches/${$("ml-target-batch").value}`);
        $("ml-target-result").textContent = `Модель № ${result.run_id} · целевая загрузка № ${result.target_batch_id}. Всего ${result.total}, обработано ${result.included}, исключено ${result.excluded}. Нулевая численность: ${result.excluded_zero??'н/д'}, отсутствует: ${result.excluded_missing??'н/д'}. Без повторного обучения.`;
        const old=$('rc3-target-bars');if(old)old.remove();const chart=RC3.bars('Распределение по кластерам',Object.entries(result.cluster_counts).map(([name,value])=>({name:'Кластер '+name,value})),Math.max(1,...Object.values(result.cluster_counts)));chart.id='rc3-target-bars';$('ml-target-result').after(chart);
    } catch (error) { showMessage(error.message, true); }
});


// Обучение классификаторов диапазона численности, исследовательский сценарий.
let headcountPredictionRun = null;
function headcountPredictionRows(targetId, rows) {
    const tbody = $(targetId);
    tbody.replaceChildren();
    for (const cells of rows) {
        const tr = document.createElement("tr");
        for (const value of cells) addCell(tr, value == null ? "Нет данных" : value);
        tbody.appendChild(tr);
    }
}
$("run-headcount-prediction").addEventListener("click", async () => {
    const batch = $("analysis-batch").value;
    if (!batch) return showMessage("Выбери загрузку для обучения.", true);
    const btn = $("run-headcount-prediction");
    btn.disabled = true;
    $("headcount-prediction-output").hidden = true;
    $("headcount-prediction-status").textContent = "Обучение и проверка...";
    try {
        const r = await api(`/api/batches/${batch}/headcount-prediction`, {method:"POST"});
        headcountPredictionRun = r.run_id;
        $("headcount-prediction-status").textContent = `Эксперимент № ${r.run_id}. Обучение ${r.split.train}, тест ${r.split.test}. Выбрана модель ${r.best_model}. Дополнительные модели: ${(r.comparison_run_ids || []).join(", ") || "нет"}.`;
        headcountPredictionRows("headcount-cv-rows", r.cv_candidates.map(x => [x.model, x.cv_macro_f1_mean, x.cv_macro_f1_std, x.cv_recall_s2_mean ?? "Нет данных", x.cv_recall_s3_mean ?? "Нет данных"]));
        const metricRow = (name, m) => [name, m.macro_f1, m.balanced_accuracy, m.accuracy];
        headcountPredictionRows("headcount-test-rows", [
            metricRow(r.best_model, r.test_metrics), metricRow("Random Forest (сравнение)", r.reference_rf_test_metrics), metricRow("dummy (контроль)", r.dummy_test_metrics)
        ]);
        headcountPredictionRows("headcount-recall-rows", r.labels.map(label => [
            label,
            r.test_metrics.recall_by_class?.[label] ?? "Нет данных",
            r.reference_rf_test_metrics.recall_by_class?.[label] ?? "Нет данных",
            r.test_metrics.actual_counts?.[label] ?? 0
        ]));
        const compared = r.test_metrics.macro_f1 - r.reference_rf_test_metrics.macro_f1;
        $("headcount-quality-note").textContent =
            `Повторная CV (${r.cv_folds} оценок) выбрала ${r.best_model}. ` +
            `Разность Macro F1 на прежнем тесте относительно Random Forest: ${compared.toFixed(4)}. ` +
            `Тест уже использовался в предыдущем исследовании, поэтому это диагностическое сравнение, ` +
            `а не независимое подтверждение улучшения.`;
        headcountPredictionRows("headcount-confusion-rows", r.test_metrics.confusion_matrix.map((row, i) => [r.labels[i], ...row]));
        const anchor=$('headcount-confusion-rows').closest('.table-wrap');
        const matrices=RC3.el('div',null,'rc3-matrices');
        for(const [name,m] of [[r.best_model,r.test_metrics],['Random Forest',r.reference_rf_test_metrics],['dummy',r.dummy_test_metrics]]) if(m?.confusion_matrix) matrices.append(RC3.matrix(RC3.label(name),r.labels,m.confusion_matrix));
        RC3.put('rc3-headcount-matrices',matrices,anchor);anchor.hidden=true;
        RC3.put('rc3-headcount-f1',RC3.bars('Macro F1 на отложенных наблюдениях',[[r.best_model,r.test_metrics],['Random Forest',r.reference_rf_test_metrics],['dummy',r.dummy_test_metrics]].map(([name,m])=>({name,value:m.macro_f1}))),$('headcount-test-rows').closest('.table-wrap'));
        $("headcount-prediction-output").hidden = false;
    } catch (error) {
        $("headcount-prediction-status").textContent = "Ошибка обучения.";
        showMessage(error.message, true);
    } finally { btn.disabled = false; }
});
$("headcount-predict").addEventListener("click", async () => {
    if (!headcountPredictionRun) return showMessage("Сначала обучи модель.", true);
    try {
        const r = await api(`/api/headcount-predictions/${headcountPredictionRun}/predict`, {
            method:"POST", headers:{"Content-Type":"application/json"},
            body: JSON.stringify({employers:[{
                region_code:$("headcount-predict-region").value.trim(),
                okved_code:$("headcount-predict-okved").value.trim(),
                name:$("headcount-predict-name").value.trim()
            }]})
        });
        $("headcount-predict-result").textContent = `Оценочный диапазон: ${r.results[0].predicted_segment}. ${r.warning}`;
    } catch (error) { showMessage(error.message, true); }
});

// V15 repeated holdout robustness diagnostics. Does not retrain a production predictor.
$("run-headcount-stability").addEventListener("click", async () => {
    const batch = $("analysis-batch").value;
    if (!batch) return showMessage("Сначала выбери загрузку.", true);
    const btn = $("run-headcount-stability");
    btn.disabled = true;
    $("headcount-stability-output").hidden = true;
    $("headcount-stability-status").textContent = "Проверка пяти разделений...";
    try {
        const r = await api(`/api/batches/${batch}/headcount-stability`, {method:"POST"});
        $("headcount-stability-status").textContent = `Эксперимент № ${r.run_id}. ${r.eligible_count} организаций. Разделений ${r.seeds.length}.`;
        headcountPredictionRows("headcount-stability-summary", r.summary.map(x => [
            x.model, x.test_macro_f1_mean, x.test_macro_f1_std,
            x.test_macro_f1_min, x.test_macro_f1_max, x.balanced_accuracy_mean,
            x.recall_s2_mean, x.recall_s3_mean, x.s2_detected_runs, x.s3_detected_runs
        ]));
        headcountPredictionRows("headcount-stability-splits", r.per_split.map(x => [
            x.seed, x.model, x.train_n, x.test_n, x.train_macro_f1,
            x.test_macro_f1, x.recall_s2, x.recall_s3
        ]));
        $("headcount-stability-note").textContent = r.limitations;
        RC3.put('rc3-stability-bars',RC3.bars('Средний Macro F1',r.summary.map(x=>({name:x.model,value:x.test_macro_f1_mean}))),$('headcount-stability-summary').closest('.table-wrap'));
        RC3.put('rc3-stability-lines',RC3.line('Устойчивость по разделениям',r.seeds,r.summary.map(m=>({name:RC3.label(m.model),values:r.seeds.map(seed=>r.per_split.find(x=>x.seed===seed&&x.model===m.model)?.test_macro_f1)})),1),$('headcount-stability-summary').closest('.table-wrap'));
        $("headcount-stability-output").hidden = false;
    } catch (e) {
        $("headcount-stability-status").textContent = "Ошибка эксперимента.";
        showMessage(e.message, true);
    } finally { btn.disabled = false; }
});


// V16. Применение сохраненных классификаторов без повторного fit().
let showcaseLoadedBatch = null;
let showcaseRunList = [];

function showcaseOption(text, value) {
    const opt = document.createElement("option");
    opt.textContent = text;
    opt.value = value;
    return opt;
}
function showcaseSetMode() {
    const mode = $("showcase-mode").value;
    $("showcase-missing-wrap").hidden = mode !== "missing";
    $("showcase-inn-wrap").hidden = mode !== "inn";
    $("showcase-manual-wrap").hidden = mode !== "manual";
    $("showcase-output").hidden = true;
}
async function loadShowcase() {
    const batch = $("showcase-batch").value;
    if (!batch) return;
    if (batch === showcaseLoadedBatch) return;
    showcaseLoadedBatch = null;
    $("showcase-output").hidden = true;
    $("showcase-status").textContent = "Загрузка моделей и примеров работодателей...";
    try {
        const [runs, candidates] = await Promise.all([
            api(`/api/ml-showcase/batches/${encodeURIComponent(batch)}/models`),
            api(`/api/ml-showcase/batches/${encodeURIComponent(batch)}/missing?limit=30`),
        ]);
        if ($("showcase-batch").value !== batch) return;
        showcaseRunList = runs;
        for (const name of ["showcase-model", "showcase-compare"]) $(name).replaceChildren();
        $("showcase-compare").appendChild(showcaseOption("Не сравнивать", ""));
        for (const r of runs) {
            const title = `Эксперимент № ${r.run_id} · ${r.model} · Macro F1 ${r.macro_f1 ?? "н/д"}`;
            $("showcase-model").appendChild(showcaseOption(title, String(r.run_id)));
            $("showcase-compare").appendChild(showcaseOption(title, String(r.run_id)));
        }
        updateShowcaseCompare();
        $("showcase-missing").replaceChildren();
        for (const candidate of candidates) {
            const text = `${candidate.inn} · ${candidate.name} · ${candidate.region_code || "регион н/д"} · ${candidate.okved_code || "ОКВЭД н/д"}`;
            $("showcase-missing").appendChild(showcaseOption(text, candidate.inn));
        }
        if (!candidates.length) $("showcase-mode").value = "inn";
        showcaseSetMode();
        showcaseLoadedBatch = batch;
        $("showcase-model-note").textContent = `${runs.length} сохраненных моделей для этой загрузки. Для сравнения доступны разные алгоритмы с одинаковыми признаками и разделением наблюдений. Старые результаты обучения могут использовать уже просмотренную тестовую выборку.`;
        $("showcase-status").textContent = runs.length ? "Модели готовы к применению." : "Нет сохраненных классификаторов. Сначала обучи классификатор в разделе «Запуск анализа».";
    } catch (error) {
        $("showcase-status").textContent = "Не удалось загрузить данные.";
        showMessage(error.message, true);
    }
}
function updateShowcaseCompare() {
    const primary = showcaseRunList.find(r => String(r.run_id) === $("showcase-model").value);
    for (const opt of $("showcase-compare").options) {
        const candidate = showcaseRunList.find(r => String(r.run_id) === opt.value);
        opt.disabled = !!(primary && candidate && (candidate.model === primary.model || !primary.comparison_key || candidate.comparison_key !== primary.comparison_key));
    }
    if ($("showcase-compare").selectedOptions[0]?.disabled) $("showcase-compare").value = "";
}
$("showcase-model").addEventListener("change", updateShowcaseCompare);
$("showcase-batch").addEventListener("change", loadShowcase);
$("showcase-refresh").addEventListener("click", () => { showcaseLoadedBatch = null; loadShowcase(); });
$("showcase-mode").addEventListener("change", showcaseSetMode);
$("showcase-predict").addEventListener("click", async () => {
    const batch = $("showcase-batch").value;
    const primary = Number($("showcase-model").value);
    const compare = $("showcase-compare").value;
    if (!batch || !primary) return showMessage("Выбери загрузку и обученную модель.", true);
    if (compare && Number(compare) === primary) return showMessage("Для сравнения выбери другую модель.", true);
    const mode = $("showcase-mode").value;
    const body = {run_ids: compare ? [primary, Number(compare)] : [primary]};
    if (mode === "manual") {
        body.employer = {
            region_code: $("showcase-region").value.trim(),
            okved_code: $("showcase-okved").value.trim(),
            name: $("showcase-name").value.trim(),
        };
    } else {
        body.inn = (mode === "inn" ? $("showcase-inn").value : $("showcase-missing").value).trim();
    }
    const btn = $("showcase-predict");
    btn.disabled = true;
    $("showcase-output").hidden = true;
    $("showcase-status").textContent = "Применение сохраненной модели...";
    try {
        const r = await api(`/api/ml-showcase/batches/${encodeURIComponent(batch)}/predict`, {
            method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
        });
        $("showcase-employer").textContent = `${r.name}${r.inn ? " · ИНН " + r.inn : ""}`;
        $("showcase-inputs").textContent = `Регион ${r.region_code || "не указан"}, ОКВЭД ${r.okved_code || "не указан"}. Дата среза ${r.snapshot_date}.`;
        const area = $("showcase-predictions");
        area.replaceChildren();
        for (const pred of r.predictions) {
            const card = document.createElement("div");
            card.className = "showcase-prediction";
            const title = document.createElement("strong");
            title.textContent = `${pred.predicted_segment} · ${pred.predicted_range}`;
            const model = document.createElement("p");
            model.textContent = `Эксперимент № ${pred.run_id}, ${pred.model}. Macro F1 на тесте ${pred.test_macro_f1 ?? "нет данных"}; Recall этого класса на тестовой выборке ${pred.test_recall_segment == null ? "нет данных" : (100*pred.test_recall_segment).toFixed(1)+"%"} (не вероятность точности индивидуального прогноза).`;
            card.append(title, model);
            area.appendChild(card);
        }
        const explanations = $("showcase-explanations");
        explanations.replaceChildren();
        for (const pred of r.predictions) {
            const card = document.createElement("div");
            card.className = "showcase-explanation";
            const head = document.createElement("h3");
            head.textContent = `Эксперимент № ${pred.run_id} · ${pred.model}`;
            card.appendChild(head);
            if (pred.class_probabilities) {
                const prob = document.createElement("p");
                prob.textContent = "Оценки классов по модели: " + Object.entries(pred.class_probabilities)
                    .map(([k,v]) => `${k} ${(100*v).toFixed(1)}%`).join(" · ");
                card.appendChild(RC3.bars("Оценки классов",Object.entries(pred.class_probabilities).map(([name,value])=>({name,value,text:RC3.fmt(value*100,1)+"%"}))));
                const caveat = document.createElement("p");
                caveat.className = "muted";
                caveat.textContent = "Оценки predict_proba не калиброваны и не равны достоверности ответа для конкретной организации.";
                card.appendChild(caveat);
            }
            const explanation = pred.explanation || {};
            const note = document.createElement("p");
            note.textContent = explanation.message || "Локальное объяснение не поддерживается.";
            card.appendChild(note);
            if (explanation.method === "linear_contributions") {
                const score = document.createElement("p");
                score.textContent = `Линейная оценка класса ${explanation.predicted_class}: ${explanation.linear_score}; свободный член: ${explanation.intercept}.`;
                card.appendChild(score);
                const ul = document.createElement("ul");
                for (const item of explanation.features) {
                    const li = document.createElement("li");
                    li.textContent = `${item.feature}: ${item.contribution > 0 ? "+" : ""}${item.contribution}`;
                    ul.appendChild(li);
                }
                card.appendChild(RC3.contributions(explanation.features));
                const reminder = document.createElement("p");
                reminder.className = "muted";
                reminder.textContent = "Показаны крупнейшие по модулю вклады. Их сумма без остальных признаков не обязана совпадать с общей оценкой.";
                card.appendChild(reminder);
            }
            explanations.appendChild(card);
        }
        const neighbors = $("showcase-neighbors");
        neighbors.replaceChildren();
        const similar = r.similar_organizations || {neighbors:[]};
        for (const neighbor of similar.neighbors) {
            const item = document.createElement("div");
            item.className = "showcase-neighbor";
            const title = document.createElement("strong");
            title.textContent = `${neighbor.name} · ИНН ${neighbor.inn}`;
            const details = document.createElement("p");
            const parts = [neighbor.reasons.same_region ? "совпадает регион" : null,
                neighbor.reasons.same_okved_class ? "совпадает класс ОКВЭД" : null,
                neighbor.reasons.same_detailed_okved ? "совпадает детальный ОКВЭД" : null,
                `сходство названий ${(100*neighbor.reasons.name_cosine).toFixed(1)}%`].filter(Boolean);
            details.textContent = `${parts.join(" · ")}. Индекс сходства ${(100*neighbor.similarity).toFixed(1)}%. ` +
                `Сегмент по известным данным: ${neighbor.known_segment || "численность неизвестна"}.`;
            item.append(title, details, RC3.bars("Индекс сходства",[{name:"Сходство",value:neighbor.similarity,text:RC3.fmt(neighbor.similarity*100,1)+"%"}]));
            neighbors.appendChild(item);
        }
        $("showcase-neighbors-note").textContent = `Сопоставлено записей: ${similar.searched ?? 0}. ` +
            (similar.truncated ? "Поиск ограничен первыми 10 000 работодателями загрузки. " : "") +
            (similar.method || "Подходящих соседей не найдено.");
        $("showcase-agreement").textContent = r.predictions.length < 2 ? "" :
            (r.models_agree ? "Обе сохраненные модели выдали одинаковую группу." : "Модели не согласны в оценке группы. Это демонстрирует неопределенность прогноза.");
        $("showcase-fact").textContent = r.actual_employee_count === null ?
            "Фактическая численность неизвестна. Проверить правильность этого конкретного прогноза невозможно." :
            `В исходных данных указано ${r.actual_employee_count} сотрудников, сегмент по правилам ${r.actual_segment}. Это значение не передавалось классификатору.`;
        $("showcase-output").hidden = false;
        const allowSave = Boolean(r.inn) && r.actual_employee_count === null;
        $("showcase-journal-save-wrap").hidden = !allowSave;
        $("showcase-journal-save").dataset.runId = String(primary);
        $("showcase-journal-save").dataset.runIds = JSON.stringify(body.run_ids);
        $("showcase-journal-save").textContent=body.run_ids.length>1?"Сохранить оба прогноза":"Сохранить прогноз в журнал";
        $("showcase-journal-save").dataset.batchId = String(batch);
        $("showcase-journal-save").dataset.inn = r.inn || "";
        $("showcase-journal-save-status").textContent = "";
        $("showcase-status").textContent = "Прогноз рассчитан без переобучения модели. Данные работодателя не изменены.";
    } catch (error) {
        $("showcase-status").textContent = "Не удалось рассчитать прогноз.";
        showMessage(error.message, true);
    } finally { btn.disabled = false; }
});


// V18. Read-only visualization of persisted K-means clusters and RULES intersections.
let clusterViewLoadedBatch = "";
const CLUSTER_COLORS = ["#4682b4", "#32a38a", "#d69d4c", "#7c6fd0", "#d96b7c"];
function clusterViewOption(title, id) {
    const el = document.createElement("option");
    el.value = String(id); el.textContent = title; return el;
}
function svgNode(name, attrs = {}) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    return el;
}
function clusterColor(index) { return CLUSTER_COLORS[index % CLUSTER_COLORS.length]; }
function renderClusterKpis(data) {
    const wrap = $("cluster-view-kpis");
    wrap.replaceChildren();
    const largest = [...data.clusters].sort((a, b) => b.count - a.count)[0];
    const cards = [
        { value: data.total_clustered, label: "Организаций в K-means", hint: "Только записи с положительной численностью работников." },
        { value: data.clusters.length, label: "Число кластеров", hint: "Столько групп модель выделила в выбранном расчете." },
        { value: largest ? `K${largest.cluster}` : "—", label: "Крупнейший кластер", hint: largest ? `${largest.count} организаций, ${(largest.share * 100).toFixed(1)}% выборки.` : "Нет данных." },
    ];
    for (const item of cards) {
        const card = document.createElement("div"); card.className = "cluster-kpi";
        const strong = document.createElement("strong"); strong.textContent = String(item.value);
        const span = document.createElement("span"); span.textContent = `${item.label}. ${item.hint}`;
        card.append(strong, span); wrap.appendChild(card);
    }
}
function renderClusterBarChart(clusters) {
    const svg = $("cluster-view-bars-chart");
    svg.replaceChildren();
    if (!clusters.length) return;
    const width = 640, height = 260, ml = 52, mr = 16, mt = 16, mb = 34;
    const chartW = width - ml - mr, chartH = height - mt - mb;
    const maxCount = Math.max(...clusters.map(c => c.count), 1);
    const ticks = 4;
    for (let i = 0; i <= ticks; i++) {
        const value = maxCount * i / ticks;
        const y = mt + chartH - chartH * i / ticks;
        svg.appendChild(svgNode("line", {x1: ml, y1: y, x2: width - mr, y2: y, class: "cluster-grid-line"}));
        const label = svgNode("text", {x: ml - 8, y: y + 4, "text-anchor": "end", class: "cluster-tick-label"});
        label.textContent = Math.round(value).toString(); svg.appendChild(label);
    }
    svg.appendChild(svgNode("line", {x1: ml, y1: mt + chartH, x2: width - mr, y2: mt + chartH, class: "cluster-axis-line"}));
    const barGap = 22;
    const barWidth = Math.min(108, (chartW - barGap * (clusters.length - 1)) / clusters.length);
    const totalBarsWidth = clusters.length * barWidth + (clusters.length - 1) * barGap;
    let x = ml + (chartW - totalBarsWidth) / 2;
    for (const c of clusters) {
        const h = chartH * c.count / maxCount;
        const y = mt + chartH - h;
        svg.appendChild(svgNode("rect", {x, y, width: barWidth, height: h, rx: 8, fill: clusterColor(c.cluster)}));
        svg.appendChild(svgNode("rect", {x, y, width: barWidth, height: h, rx: 8, class: "cluster-bar-outline"}));
        const v = svgNode("text", {x: x + barWidth / 2, y: y - 8, "text-anchor": "middle", class: "cluster-value-label"});
        v.textContent = `${c.count} • ${(c.share * 100).toFixed(1)}%`; svg.appendChild(v);
        const l = svgNode("text", {x: x + barWidth / 2, y: mt + chartH + 18, "text-anchor": "middle", class: "cluster-axis-label"});
        l.textContent = `K${c.cluster}`; svg.appendChild(l);
        x += barWidth + barGap;
    }
}
function renderClusterRangeChart(clusters) {
    const svg = $("cluster-view-range-chart");
    svg.replaceChildren();
    if (!clusters.length) return;
    const width = 640, height = 260, ml = 78, mr = 18, mt = 18, mb = 36;
    const chartW = width - ml - mr, chartH = height - mt - mb;
    const yStep = chartH / clusters.length;
    const maxV = Math.max(...clusters.map(c => c.max), 1);
    const xFor = v => ml + chartW * Math.log1p(v) / Math.log1p(maxV);
    const tickValues = [1, 5, 15, 50, maxV].filter((v, i, arr) => arr.indexOf(v) === i && v <= maxV).sort((a, b) => a - b);
    for (const tick of tickValues) {
        const x = xFor(tick);
        svg.appendChild(svgNode("line", {x1: x, y1: mt, x2: x, y2: mt + chartH, class: "cluster-grid-line"}));
        const label = svgNode("text", {x, y: mt + chartH + 18, "text-anchor": "middle", class: "cluster-tick-label"});
        label.textContent = String(tick); svg.appendChild(label);
    }
    clusters.forEach((c, idx) => {
        const y = mt + yStep * idx + yStep / 2;
        const label = svgNode("text", {x: ml - 12, y: y + 4, "text-anchor": "end", class: "cluster-axis-label"});
        label.textContent = `K${c.cluster}`; svg.appendChild(label);
        svg.appendChild(svgNode("line", {x1: xFor(c.min), y1: y, x2: xFor(c.max), y2: y, class: "cluster-range-line"}));
        svg.appendChild(svgNode("line", {x1: xFor(c.median), y1: y - 12, x2: xFor(c.median), y2: y + 12, class: "cluster-median-marker"}));
        svg.appendChild(svgNode("circle", {cx: xFor(c.center || c.mean), cy: y, r: 5, fill: clusterColor(c.cluster), class: "cluster-center-marker"}));
        const note = svgNode("text", {x: width - mr, y: y - 16, "text-anchor": "end", class: "cluster-tick-label"});
        note.textContent = `мин. ${c.min} · медиана ${c.median} · макс. ${c.max}`; svg.appendChild(note);
    });
    const bottom = svgNode("text", {x: width / 2, y: height - 6, "text-anchor": "middle", class: "cluster-axis-label"});
    bottom.textContent = "Численность сотрудников (логарифмическая шкала)"; svg.appendChild(bottom);
}
function renderClusterSamples(points) {
    const dots = $("cluster-view-dots"); dots.replaceChildren();
    if (!points.length) return;
    const maxValue = Math.max(2, ...points.map(x => x.employee_count));
    const byCluster = new Map();
    for (const point of points) {
        if (!byCluster.has(point.cluster)) byCluster.set(point.cluster, []);
        byCluster.get(point.cluster).push(point);
    }
    const orderedClusters = [...byCluster.keys()].sort((a, b) => a - b);
    orderedClusters.forEach((cluster, idx) => {
        const tag = document.createElement("div");
        tag.style.position = "absolute"; tag.style.left = "8px"; tag.style.top = `${10 + idx * 33}%`;
        tag.style.fontSize = "12px"; tag.style.color = "#5f7185"; tag.textContent = `K${cluster}`;
        dots.appendChild(tag);
    });
    for (const point of points) {
        const clusterIndex = orderedClusters.indexOf(point.cluster);
        const dot = document.createElement("span"); dot.className = "cluster-dot";
        dot.style.background = clusterColor(point.cluster);
        dot.style.left = `${6 + 91 * Math.log1p(point.employee_count) / Math.log1p(maxValue)}%`;
        dot.style.top = `${18 + clusterIndex * 33 + (point.observation_id % 7) * 1.55}%`;
        dot.title = `K${point.cluster}, ${point.employee_count} сотрудников, наблюдение № ${point.observation_id}`;
        dots.appendChild(dot);
    }
}
function renderClusterHeatmap(cmp) {
    const wrap = $("cluster-view-heatmap");
    wrap.replaceChildren();
    if (!cmp) { wrap.hidden = true; return; }
    wrap.hidden = false;
    const rows = cmp.matrix || [];
    const labels = cmp.labels || [];
    wrap.style.gridTemplateColumns = `minmax(120px, 1.1fr) repeat(${labels.length}, minmax(92px, 1fr))`;
    const corner = document.createElement("div"); corner.className = "cluster-heatmap-cell cluster-heatmap-header"; corner.textContent = "K-means / RULES";
    wrap.appendChild(corner);
    for (const label of labels) {
        const cell = document.createElement("div"); cell.className = "cluster-heatmap-cell cluster-heatmap-header"; cell.textContent = label; wrap.appendChild(cell);
    }
    const maxValue = Math.max(1, ...rows.flatMap(row => labels.map(label => row.counts[label] || 0)));
    for (const row of rows) {
        const rowHead = document.createElement("div"); rowHead.className = "cluster-heatmap-cell cluster-heatmap-rowhead"; rowHead.textContent = `Кластер ${row.cluster}`; wrap.appendChild(rowHead);
        const rowTotal = labels.reduce((sum, label) => sum + (row.counts[label] || 0), 0) || 1;
        for (const label of labels) {
            const value = row.counts[label] || 0;
            const intensity = value / maxValue;
            const cell = document.createElement("div"); cell.className = "cluster-heatmap-cell";
            cell.style.background = `rgba(70,130,180, ${0.06 + intensity * 0.52})`;
            const main = document.createElement("div"); main.className = "cluster-heatmap-value"; main.textContent = String(value);
            const share = document.createElement("div"); share.className = "cluster-heatmap-share"; share.textContent = `${(100 * value / rowTotal).toFixed(1)}% строки`;
            cell.append(main, share); wrap.appendChild(cell);
        }
    }
}
async function loadClusterViewRuns() {
    const batch = $("cluster-view-batch").value;
    if (!batch || batch === clusterViewLoadedBatch) return;
    $("cluster-view-output").hidden = true;
    $("cluster-view-status").textContent = "Загрузка сохраненных расчетов...";
    try {
        const data = await api(`/api/cluster-showcase/batches/${encodeURIComponent(batch)}/runs`);
        if ($("cluster-view-batch").value !== batch) return;
        const km = data.runs.filter(r => r.method === "KMEANS");
        const rules = data.runs.filter(r => r.method === "RULES");
        $("cluster-view-run").replaceChildren(...km.map(r => clusterViewOption(`K-means № ${r.run_id} · ${r.kind==="full_batch"?"Полная выборка":r.kind==="holdout_80_20_v1"?"Эксперимент 80/20":r.kind}`, r.run_id)));
        $("cluster-view-rules").replaceChildren(clusterViewOption("Не сравнивать", ""), ...rules.map(r => clusterViewOption(`RULES № ${r.run_id}`, r.run_id)));
        if (rules.length) $("cluster-view-rules").value = String(rules[0].run_id);
        clusterViewLoadedBatch = batch;
        $("cluster-view-status").textContent = km.length ? `${km.length} сохраненных расчетов K-means и ${rules.length} RULES.` : "Сохраненных кластеров нет. Запусти K-means в разделе «Запуск анализа».";
    } catch (error) { $("cluster-view-status").textContent = error.message; }
}
$("cluster-view-batch").addEventListener("change", () => { clusterViewLoadedBatch = ""; loadClusterViewRuns(); });
$("cluster-view-show").addEventListener("click", async () => {
    const run = $("cluster-view-run").value;
    if (!run) { $("cluster-view-status").textContent = "Выбери сохраненный расчет K-means."; return; }
    const rules = $("cluster-view-rules").value;
    $("cluster-view-status").textContent = "Загрузка результатов...";
    $("cluster-view-output").hidden = true;
    try {
        const data = await api(`/api/cluster-showcase/runs/${encodeURIComponent(run)}${rules ? `?rules_id=${encodeURIComponent(rules)}` : ""}`);
        $("cluster-view-description").textContent = `${data.total_clustered} организаций; дата среза ${data.snapshot_date}. ${data.feature_description} ${data.note}`;
        renderClusterKpis(data);
        const summary = $("cluster-view-summary"); summary.replaceChildren();
        for (const c of data.clusters) {
            const row = document.createElement("tr");
            for (const value of [`K${c.cluster}`, c.count, `${(100 * c.share).toFixed(1)}%`, c.center ?? "нет данных", c.min, c.median, c.max, (c.top_okved_classes || []).map(x => `${x.code} (${x.count})`).join(", ")]) addCell(row, value);
            summary.appendChild(row);
        }
        renderClusterBarChart(data.clusters);
        renderClusterRangeChart(data.clusters);
        renderClusterSamples(data.samples || []);
        const cmp = data.comparison;
        $("cluster-view-rules-note").textContent = cmp ? `Расчет RULES № ${cmp.rules_run_id}; совпавших наблюдений ${cmp.matched}; без результата RULES ${cmp.without_rules_match}. ${cmp.note}` : "Для сравнения выбери расчет RULES.";
        renderClusterHeatmap(cmp);
        const head = $("cluster-view-matrix-head"); const body = $("cluster-view-matrix-body");
        body.closest(".table-wrap").hidden=true;
        head.replaceChildren(); body.replaceChildren();
        if (cmp) {
            const header = document.createElement("tr");
            for (const label of ["K-means / RULES", ...cmp.labels]) addCell(header, label, true);
            head.appendChild(header);
            for (const item of cmp.matrix) {
                const tr = document.createElement("tr"); addCell(tr, `Кластер ${item.cluster}`, true);
                for (const label of cmp.labels) addCell(tr, item.counts[label] ?? 0);
                body.appendChild(tr);
            }
        }
        $("cluster-view-output").hidden = false;
        $("cluster-view-status").textContent = "Отображены результаты сохраненного расчета. Обучение не запускалось.";
    } catch (error) { $("cluster-view-status").textContent = error.message; }
});

// V19. Only official FNS publication, explicit user-triggered bounded import.
let fnsCheckedSnapshot = null;
$("fns-check").addEventListener("click", async () => {
    const btn = $("fns-check"); btn.disabled = true;
    $("fns-import").disabled = true;
    fnsCheckedSnapshot = null;
    $("fns-auto-status").textContent = "Проверяем официальный источник ФНС...";
    try {
        const source = await api("/api/fns-auto/latest");
        fnsCheckedSnapshot = source.snapshot_date;
        const info = $("fns-source-info");
        info.hidden = false;
        info.textContent = `Дата среза: ${source.snapshot_date}. Файл: ${source.filename}. ${source.description}`;
        $("fns-import").disabled = false;
        $("fns-auto-status").textContent = "Источник проверен. Для записи данных нажми кнопку загрузки.";
    } catch (error) {
        $("fns-auto-status").textContent = `Источник недоступен: ${error.message}`;
    } finally { btn.disabled = false; }
});
$("fns-import").addEventListener("click", async () => {
    if (!fnsCheckedSnapshot) return;
    const btn = $("fns-import"); btn.disabled = true;
    $("fns-check").disabled = true;
    $("fns-auto-status").textContent = "Получаем XML из официального ZIP ФНС и проверяем организации. Операция может занять время.";
    try {
        const result = await api("/api/fns-auto/import", {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({limit: Number($("fns-import-limit").value), expected_snapshot: fnsCheckedSnapshot}),
        });
        $("fns-auto-status").textContent = `Импорт № ${result.batch_id} завершен. Дата ${result.snapshot_date}; организаций ${result.observations_created}; новых ${result.employers_created}; XML просмотрено ${result.xml_members_read}.`;
        await loadBatches();
    } catch (error) {
        $("fns-auto-status").textContent = `Импорт не выполнен: ${error.message}`;
    } finally { btn.disabled = false; $("fns-check").disabled = false; }
});

// V20. Read-only source catalog and historical readiness audit.
let historySourcesLoaded = false;
async function loadHistorySources() {
    if (historySourcesLoaded) return;
    try {
        const data = await api('/api/history-audit/sources');
        const wrap = $("history-source-list"); wrap.replaceChildren();
        for (const item of data.sources) {
            const card = document.createElement('div'); card.className = 'history-source';
            const head = document.createElement('div');
            const link = document.createElement('a'); link.href = item.url; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = item.title;
            head.append(link);
            const dataText = document.createElement('p'); dataText.textContent = item.data;
            const status = document.createElement('p'); status.textContent = item.status;
            const caveat = document.createElement('p'); caveat.className = 'muted'; caveat.textContent = item.caveat;
            card.append(head, dataText, status, caveat); wrap.append(card);
        }
        $("history-sources-status").textContent = 'Каталог справочный, подключение внешних источников будет реализовываться отдельными этапами.';
        historySourcesLoaded = true;
    } catch(error) { $("history-sources-status").textContent = error.message; }
}
function historyMetric(label, value) {
    const card = document.createElement('div'); card.className = 'history-metric';
    const strong = document.createElement('strong'); strong.textContent = String(value);
    const span = document.createElement('span'); span.textContent = label;
    card.append(strong, span); return card;
}
$("history-compare").addEventListener('click', async () => {
    const earlier = $("history-earlier").value;
    const later = $("history-later").value;
    $("history-results").hidden = true;
    if (!earlier || !later || earlier === later) {
        $("history-status").textContent = 'Выбери две разные завершенные загрузки.';
        return;
    }
    const button = $("history-compare"); button.disabled = true;
    $("history-status").textContent = 'Сопоставление организаций...';
    try {
        const result = await api(`/api/history-audit/compare?earlier_id=${encodeURIComponent(earlier)}&later_id=${encodeURIComponent(later)}`);
        $("history-metrics").replaceChildren(
            historyMetric('Общих ИНН', result.matched_inn),
            historyMetric('Только в раннем срезе', result.only_earlier),
            historyMetric('Только в позднем срезе', result.only_later),
            historyMetric('Разные отчетные годы', result.paired_different_employee_year),
            historyMetric('Один отчетный год', result.paired_same_employee_year),
            historyMetric('Нет сопоставимой пары', result.paired_without_comparable_employee_year),
        );
        $("history-note").textContent = result.note;
        const head = $("history-transition-head"); const body = $("history-transition-body");
        head.replaceChildren(); body.replaceChildren();
        const header = document.createElement('tr');
        for (const label of ['Было / стало', ...result.transition_labels]) addCell(header, label, true);
        head.append(header);
        for (const row of result.transitions) {
            const tr = document.createElement('tr'); addCell(tr, row.from, true);
            for (const label of result.transition_labels) addCell(tr, row.counts[label] || 0);
            body.append(tr);
        }
        const examples = $("history-examples"); examples.replaceChildren();
        for (const item of result.examples) {
            const tr = document.createElement('tr');
            for (const value of [item.inn, item.name, item.old_year, item.new_year, item.old_count, item.new_count, `${item.old_segment} → ${item.new_segment}`]) addCell(tr, value);
            examples.append(tr);
        }
        $("history-results").hidden = false;
        $("history-status").textContent = `${result.matched_inn} общих ИНН; сопоставимых записей разных отчетных лет ${result.paired_different_employee_year}.`;
    } catch(error) { $("history-status").textContent = error.message; }
    finally { button.disabled = false; }
});

// V21. Read-only unsupervised anomaly screening.
function loadAnomalySelection() {
    if (!$('anomaly-batch').value && state.batches.length) fillBatchSelect('anomaly-batch');
}
$('anomaly-run').addEventListener('click', async () => {
    const batch = $('anomaly-batch').value;
    if (!batch) { $('anomaly-status').textContent = 'Выбери завершенную загрузку.'; return; }
    const btn = $('anomaly-run'); btn.disabled = true;
    $('anomaly-results').hidden = true;
    $('anomaly-status').textContent = 'Проверка численности с помощью Isolation Forest...';
    try {
        const result = await api(`/api/anomalies/batches/${encodeURIComponent(batch)}`);
        const kpis = $('anomaly-kpis'); kpis.replaceChildren();
        for (const [label,value] of [
            ['Организаций с известной положительной численностью', result.eligible_count],
            ['Кандидатов для анализа',result.selected_count],
            ['Без сведений о численности',result.missing_count],
            ['Нулевая численность',result.zero_count],
            ['Медиана численности',`${result.median_headcount} чел.`],
        ]) {
            const card = document.createElement('div'); card.className = 'anomaly-kpi';
            const number = document.createElement('strong'); number.textContent = String(value);
            const desc = document.createElement('span'); desc.textContent = label;
            card.append(number, desc); kpis.append(card);
        }
        const body = $('anomaly-table'); body.replaceChildren();
        for (const item of result.items) {
            const row = document.createElement('tr');
            for (const value of [item.position,item.inn,item.name,item.employee_count,item.region_code,item.okved_code,item.outlier_score,item.explanation]) addCell(row,value);
            body.append(row);
        }
        RC3.put('rc3-anomaly-bars',RC3.bars('Наиболее необычные наблюдения · первые 15',result.items.slice(0,15).map(x=>({name:x.employee_count+' чел. · '+x.inn,value:x.outlier_score}))),body.closest('.table-wrap'));
        $('anomaly-note').textContent = result.note;
        $('anomaly-results').hidden = false;
        $('anomaly-status').textContent = `Проверено ${result.eligible_count} организаций; показано ${result.shown_count} кандидатов. Исходные сведения не изменены.`;
    } catch(error) { $('anomaly-status').textContent = error.message; }
    finally { btn.disabled = false; }
});

// V22. Read-only diagnostic quality monitoring.
let qualityMonitorLoaded = false;
async function loadQualityMonitor() {
    if (!state.batches.length) return;
    if (!$('quality-batch').options.length) fillBatchSelect('quality-batch');
    if (qualityMonitorLoaded) return;
    try {
        const response = await api('/api/quality-monitor/models');
        $('quality-model').replaceChildren(...(response.models || []).map(model => {
            const o = document.createElement('option');
            o.value = String(model.run_id);
            o.textContent = `Эксперимент № ${model.run_id} · ${model.algorithm} · загрузка № ${model.training_batch_id}`;
            return o;
        }));
        qualityMonitorLoaded = true;
        $('quality-status').textContent = response.models.length ? 'Выбери сохраненную модель и загрузку для проверки.' : 'Сохраненные классификаторы не найдены.';
    } catch(error) { $('quality-status').textContent = error.message; }
}
$('quality-run').addEventListener('click', async () => {
    const runId = $('quality-model').value;
    const batchId = $('quality-batch').value;
    if (!runId || !batchId) { $('quality-status').textContent = 'Выбери модель и загрузку.'; return; }
    const button = $('quality-run'); button.disabled = true;
    $('quality-results').hidden = true;
    $('quality-status').textContent = 'Выполняется диагностика сохраненной модели...';
    try {
        const data = await api(`/api/quality-monitor/models/${encodeURIComponent(runId)}/batches/${encodeURIComponent(batchId)}`);
        const d = data.diagnostic;
        const kpis = $('quality-kpis'); kpis.replaceChildren();
        for (const [title, value] of [
            ['Всего работодателей', d.total], ['С известной положительной численностью', d.positive],
            ['Без численности', d.missing], ['Нулевая численность', d.zero],
            ['Macro F1, диагностика', d.macro_f1 === null ? 'Нет данных' : d.macro_f1],
            ['Balanced accuracy', d.balanced_accuracy === null ? 'Нельзя рассчитать' : d.balanced_accuracy],
            ['Общие ИНН с обучением', data.overlap_inn],
        ]) {
            const card = document.createElement('div'); card.className = 'history-metric';
            const num = document.createElement('strong'); num.textContent = String(value);
            const label = document.createElement('span'); label.textContent = title;
            card.append(num, label); kpis.append(card);
        }
        $('quality-source').textContent = `Обучение на загрузке № ${data.training_batch.batch_id} (${data.training_batch.snapshot_date}); проверка № ${data.evaluation_batch.batch_id} (${data.evaluation_batch.snapshot_date}). Модель ${data.algorithm}. Сохраненный тестовый Macro F1: ${data.saved_test_macro_f1 ?? 'нет данных'}. Новый показатель диагностический и не сопоставим напрямую с независимой проверкой.`;
        const matrix = $('quality-matrix'); matrix.replaceChildren();
        const classes = $('quality-classes'); classes.replaceChildren();
        for (const [index, label] of ['S1','S2','S3'].entries()) {
            const r = document.createElement('tr'); addCell(r,label,true);
            for (const count of d.confusion_matrix[index]) addCell(r,count);
            matrix.append(r);
            const c = document.createElement('tr'); addCell(c,label,true);
            for (const value of [d.recall_by_class[label] ?? 'Нет наблюдений',d.actual_counts[label] ?? 0,d.prediction_counts[label] ?? 0]) addCell(c,value);
            classes.append(c);
        }
        const warnings = $('quality-warnings'); warnings.replaceChildren();
        for (const item of data.warnings) {
            const p = document.createElement('p'); p.textContent = item; warnings.append(p);
        }
        const matrixAnchor=$('quality-matrix').closest('.table-wrap');
        RC3.put('rc3-monitor-matrix',RC3.matrix('Матрица ошибок',['S1','S2','S3'],d.confusion_matrix),matrixAnchor);matrixAnchor.hidden=true;
        if(d.baseline_macro_f1!=null)RC3.put('rc3-monitor-baseline',RC3.bars('Сравнение с базовым правилом',[{name:'Обученная модель',value:d.macro_f1},{name:'Частый класс обучающей загрузки',value:d.baseline_macro_f1,color:'#899bad'}]),matrixAnchor);
        $('quality-results').hidden = false;
        $('quality-status').textContent = `Проверено ${d.total} организаций, для ${d.positive} известен фактический диапазон S1/S2/S3.`;
    } catch(error) { $('quality-status').textContent = error.message; }
    finally { button.disabled = false; }
});


// V23. Independent read-only comparison of saved K-means and Ward clustering.
let ccLoadedBatch = "";
async function loadComparisonRunsV23() {
    const batch = $("cc-batch").value;
    if (!batch || ccLoadedBatch === batch) return;
    $("cc-output").hidden = true;
    $("cc-status").textContent = "Загрузка расчетов K-means...";
    try {
        const data = await api(`/api/cluster-showcase/batches/${encodeURIComponent(batch)}/runs`);
        if ($("cc-batch").value !== batch) return;
        const runs = data.runs.filter(r => r.method === "KMEANS");
        const full = runs.filter(r => r.kind === "full_batch");
        const ordered = [...full, ...runs.filter(r => r.kind !== "full_batch")];
        $("cc-run").replaceChildren(...ordered.map(r => {
            const opt = document.createElement("option"); opt.value = String(r.run_id);
            opt.textContent = `K-means № ${r.run_id} · ${r.kind==="full_batch"?"Полная выборка":r.kind==="holdout_80_20_v1"?"Эксперимент 80/20":r.kind}`; return opt;
        }));
        ccLoadedBatch = batch;
        $("cc-status").textContent = runs.length ? "Выбери расчет и запусти сравнение." : "Для загрузки нет сохраненного K-means.";
    } catch (error) { $("cc-status").textContent = error.message; }
}
$("cc-batch").addEventListener("change", () => { ccLoadedBatch = ""; loadComparisonRunsV23(); });
$("cc-execute").addEventListener("click", async () => {
    const run = $("cc-run").value;
    if (!run) { $("cc-status").textContent = "Сначала выбери расчет K-means."; return; }
    const button = $("cc-execute"); button.disabled = true;
    $("cc-output").hidden = true;
    $("cc-status").textContent = "Обучение агломеративной модели и расчет сравнительных метрик...";
    try {
        const data = await api(`/api/clustering-comparison/runs/${encodeURIComponent(run)}`);
        $("cc-intro").textContent = `Срез ${data.snapshot_date}. ${data.total} организаций, ${data.k} кластера. Сохраненный K-means № ${data.run_id} (${data.protocol}). Ward рассчитан в момент запроса, без записи в БД.`;
        const kpis = $("cc-kpis"); kpis.replaceChildren();
        for (const [heading,value] of [
            ["Silhouette K-means", data.kmeans.silhouette.toFixed(4)],
            ["Silhouette Ward", data.ward.silhouette.toFixed(4)],
            ["ARI между методами", data.adjusted_rand_index.toFixed(4)]
        ]) {
            const item = document.createElement("div"); item.className = "cc-metric";
            const v = document.createElement("strong"); v.textContent = value;
            const label = document.createElement("span"); label.textContent = heading;
            item.append(v,label); kpis.appendChild(item);
        }
        const profiles = $("cc-profiles"); profiles.replaceChildren();
        const tbody = $("cc-profiles-table"); tbody.replaceChildren();
        for (const [method,group] of [["K-means",data.kmeans],["Ward",data.ward]]) {
            const box = document.createElement("div"); box.className = "cc-method";
            const title = document.createElement("h3"); title.textContent = method; box.appendChild(title);
            const maxCount = Math.max(1,...group.profiles.map(x => x.organizations));
            for (const p of group.profiles) {
                const line = document.createElement("div"); line.className = "cc-profile-line";
                const name = document.createElement("span"); name.textContent = `K${p.cluster}`;
                const track = document.createElement("div"); track.className = "cc-track";
                const bar = document.createElement("div"); bar.className = "cc-bar";
                bar.style.width = `${100*p.organizations/maxCount}%`;
                bar.style.background = ["#4682b4","#32a38a","#d69d4c","#7c6fd0"][p.cluster % 4];
                track.appendChild(bar);
                const n = document.createElement("span"); n.textContent = `${p.organizations} (${(p.share*100).toFixed(1)}%)`;
                line.append(name,track,n); box.appendChild(line);
                const row = document.createElement("tr");
                for (const val of [method,`K${p.cluster}`,p.organizations,`${(p.share*100).toFixed(1)}%`,p.min,p.median,p.max]) addCell(row,val);
                tbody.appendChild(row);
            }
            profiles.appendChild(box);
        }
        $("cc-ari").textContent = `Adjusted Rand Index = ${data.adjusted_rand_index.toFixed(4)}. Индекс учитывает соответствие организаций, а не совпадение номеров групп.`;
        const head = $("cc-cross-head"); const body = $("cc-cross-body");
        body.closest(".table-wrap").hidden=true;
        RC3.put("rc3-cc-bars",RC3.bars("Коэффициент силуэта",[{name:"K-means",value:data.kmeans.silhouette},{name:"Ward",value:data.ward.silhouette,color:"#13867e"}]),$("cc-profiles"));
        const heatmap = $("cc-heatmap");
        head.replaceChildren(); body.replaceChildren(); heatmap.replaceChildren();
        const columns = data.ward_clusters;
        const th = document.createElement("tr");
        for (const label of ["K-means / Ward", ...columns.map(x => `Ward ${x}`)]) addCell(th,label,true);
        head.appendChild(th);
        heatmap.style.gridTemplateColumns = `minmax(105px,1fr) repeat(${columns.length},minmax(75px,1fr))`;
        const max = Math.max(1,...data.matrix.flatMap(row => columns.map(c => row.ward_counts[String(c)] || 0)));
        function heatCell(value, bg, textColor) {
            const node = document.createElement("div"); node.className = "cc-heat-cell";
            node.style.background = bg;
            if (textColor) node.style.color = textColor;
            node.textContent = value; heatmap.appendChild(node);
        }
        heatCell("K-means / Ward","#edf2f8");
        for (const c of columns) heatCell(`Ward ${c}`,"#edf2f8");
        for (const row of data.matrix) {
            const tr = document.createElement("tr"); addCell(tr,`K${row.kmeans}`,true);
            heatCell(`K-means ${row.kmeans}`,"#edf2f8");
            for (const c of columns) {
                const n = row.ward_counts[String(c)] || 0;
                addCell(tr,n);
                heatCell(String(n),`rgba(70,130,180,${(0.08 + 0.58*n/max).toFixed(3)})`);
            }
            body.appendChild(tr);
        }
        const notes = $("cc-notes"); notes.replaceChildren();
        for (const note of data.notes) {
            const p = document.createElement("p"); p.textContent = note; notes.appendChild(p);
        }
        $("cc-output").hidden = false;
        $("cc-status").textContent = "Сравнение рассчитано. Сохраненные данные не изменены.";
    } catch (error) { $("cc-status").textContent = error.message; }
    finally { button.disabled = false; }
});


// V24. Explicit immutable journal for single-organization predictions.
async function loadPredictionJournal() {
    try {
        const data = await api('/api/prediction-journal');
        const body = $('showcase-journal-table'); body.replaceChildren();
        const options = [];
        for (const record of data.items) {
            const tr = document.createElement('tr');
            for (const item of [record.journal_id, record.inn, record.name, record.predicted_segment,
                                record.classifier_run_id, record.snapshot_date, record.created_at?.slice(0,19)]) addCell(tr, item);
            body.appendChild(tr);
            options.push(showcaseOption(`№ ${record.journal_id} · ${record.inn} · ${record.predicted_segment}`, String(record.journal_id)));
        }
        $('showcase-journal-entry').replaceChildren(...options);
        if (!$('showcase-journal-batch').options.length && state.batches.length) fillBatchSelect('showcase-journal-batch');
        $('showcase-journal-result').textContent = data.items.length ?
            `Записей в журнале: ${data.items.length}. Для проверки выбери более позднюю загрузку.` :
            'Журнал пуст. Рассчитай прогноз по организации без численности и нажми «Сохранить прогноз». ';
    } catch (error) {
        $('showcase-journal-result').textContent = `Не удалось прочитать журнал: ${error.message}`;
    }
}
$('showcase-journal-save').addEventListener('click', async () => {
    const btn = $('showcase-journal-save'); btn.disabled = true;
    try {
        const payload = {run_id: Number(btn.dataset.runId), batch_id: Number(btn.dataset.batchId), inn: btn.dataset.inn};
        const ids=JSON.parse(btn.dataset.runIds||'[]'); const saved=[];
        for(const id of (ids.length?ids:[payload.run_id])){const result=await api('/api/prediction-journal',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,run_id:id})});saved.push(result.record.journal_id);}
        $('showcase-journal-save-status').textContent = `Прогнозы в журнале: № ${saved.join(', № ')}.`;
        await loadPredictionJournal();
    } catch (error) { $('showcase-journal-save-status').textContent = error.message; }
    finally { btn.disabled = false; }
});
$('showcase-journal-refresh').addEventListener('click', loadPredictionJournal);
$('showcase-journal-check').addEventListener('click', async () => {
    const journalId = $('showcase-journal-entry').value;
    const batchId = $('showcase-journal-batch').value;
    if (!journalId || !batchId) {
        $('showcase-journal-result').textContent = 'Сначала выбери сохраненный прогноз и загрузку.';
        return;
    }
    const btn = $('showcase-journal-check'); btn.disabled = true;
    try {
        const save=$('rc3-save-check').checked;
        const r = await api(`/api/prediction-journal/${encodeURIComponent(journalId)}/${save?'checks':'compare'}/${encodeURIComponent(batchId)}`,save?{method:'POST'}:{});
        const h=$('rc3-check-history');h.replaceChildren();const records=await api(`/api/prediction-journal/${journalId}/checks`);if(records.length){h.append(RC3.el('h3','История проверок'));for(const c of records)h.append(RC3.el('p',`№ ${c.check_id} · загрузка № ${c.comparison_batch_id} · ${c.report.note}`,'muted'));}
        const fact = r.actual_segment ? `Факт ${r.actual_segment} (${r.actual_count} сотрудников, отчетный год ${r.employee_year ?? 'не указан'}). ` : '';
        const same = r.matches === null ? '' : (r.matches ? 'Сегменты совпали. ' : 'Сегменты различаются. ');
        $('showcase-journal-result').textContent = `Прогноз ${r.predicted_segment}. ${fact}${same}${r.note}`;
    } catch (error) { $('showcase-journal-result').textContent = error.message; }
    finally { btn.disabled = false; }
});


// V25. Read-only data quality report, all labels are escaped through textContent.
function loadDataQualitySelection() {
    if (!$('dq-batch').value && state.batches.length) fillBatchSelect('dq-batch');
}
$('dq-run').addEventListener('click', async () => {
    const batch = $('dq-batch').value;
    if (!batch) { $('dq-status').textContent = 'Выбери завершенную загрузку.'; return; }
    const button = $('dq-run'); button.disabled = true;
    $('dq-results').hidden = true;
    $('dq-status').textContent = 'Проверка сохраненных данных...';
    try {
        const r = await api(`/api/data-quality/batches/${encodeURIComponent(batch)}`);
        $('dq-summary').textContent = `Загрузка № ${r.batch_id}. Дата среза ${r.snapshot_date}. Организаций ${r.total}.`;
        const kpis = $('dq-kpis'); kpis.replaceChildren();
        for (const [label, value] of [
            ['Всего организаций', r.total],
            ['Известная положительная численность', r.headcount.positive || 0],
            ['Нулевая численность', r.headcount.zero || 0],
            ['Отсутствующая численность', r.headcount.missing || 0],
            ['Замечаний к значениям', r.suspicious_values],
        ]) {
            const card = document.createElement('div'); card.className = 'dq-kpi';
            const number = document.createElement('strong'); number.textContent = value;
            const labelEl = document.createElement('span'); labelEl.textContent = label;
            card.append(number, labelEl); kpis.append(card);
        }
        const names = {inn:'ИНН',name:'Название',region_code:'Регион',okved_code:'ОКВЭД',
            employee_count:'Численность',employee_year:'Год численности',sme_category:'Категория МСП',
            registration_date:'Дата регистрации',annual_income:'Годовой доход',income_year:'Год дохода'};
        const coverage = $('dq-coverage'); coverage.replaceChildren();
        for (const item of [...r.coverage,...(r.additional_coverage||[]).map(x=>({...x,field:"Доп. источник · "+(names[x.field]||x.field)}))]) {
            const row = document.createElement('div'); row.className = 'dq-row';
            const title = document.createElement('span'); title.textContent = names[item.field] || item.field;
            const track = document.createElement('div'); track.className = 'dq-track';
            const fill = document.createElement('div'); fill.className = 'dq-fill'; fill.style.width = `${(100*item.share).toFixed(1)}%`;
            track.appendChild(fill);
            const value = document.createElement('span'); value.textContent = `${item.present}/${r.total} (${(100*item.share).toFixed(1)}%)`;
            row.append(title,track,value); coverage.appendChild(row);
        }
        const classes = $('dq-classes'); classes.replaceChildren();
        for (const cls of ['S1','S2','S3']) {
            const tr = document.createElement('tr'); addCell(tr, cls, true); addCell(tr, r.classes[cls] || 0); classes.appendChild(tr);
        }
        const warnings = $('dq-warnings'); warnings.replaceChildren();
        for (const message of r.warnings) { const p = document.createElement('p'); p.textContent = message; warnings.appendChild(p); }
        if (!r.warnings.length) { const p = document.createElement('p'); p.textContent = 'Критических замечаний по проверенным признакам нет. Это не подтверждает репрезентативность выборки.'; warnings.appendChild(p); }
        $('dq-note').textContent = r.note;
        const issues = $('dq-issues'); issues.replaceChildren();
        for (const item of r.issue_types) { const tr = document.createElement('tr'); addCell(tr,item.label); addCell(tr,item.count); issues.appendChild(tr); }
        const examples = $('dq-examples'); examples.replaceChildren();
        for (const item of r.examples) { const tr = document.createElement('tr'); for (const field of ['inn','name','issue']) addCell(tr,item[field]); examples.appendChild(tr); }
        $('dq-results').hidden = false;
        $('dq-status').textContent = 'Проверка завершена. Исходные данные не изменены.';
    } catch (error) { $('dq-status').textContent = error.message; }
    finally { button.disabled = false; }
});


// V26. Controlled manual enrichment, never overwrite FNS observations.
let enrichmentPreviewSignature = null;
function enrichmentFormData(dryRun) {
    const form = new FormData();
    form.append('batch_id', $('enrichment-batch').value);
    form.append('source_code', $('enrichment-source').value);
    form.append('source_title', $('enrichment-title').value);
    form.append('source_snapshot_date', $('enrichment-date').value);
    form.append('dry_run', dryRun ? 'true' : 'false');
    form.append('file', $('enrichment-file').files[0]);
    return form;
}
function enrichmentSignature() {
    const f = $('enrichment-file').files[0];
    return [
        $('enrichment-batch').value, $('enrichment-source').value,
        $('enrichment-title').value, $('enrichment-date').value,
        f ? `${f.name}:${f.size}:${f.lastModified}` : ''
    ].join('|');
}
for (const id of ['enrichment-batch','enrichment-source','enrichment-title','enrichment-date','enrichment-file']) {
    const node = $(id);
    node.addEventListener(node.tagName === 'INPUT' ? 'input' : 'change', () => {
        enrichmentPreviewSignature = null;
        $('enrichment-commit').disabled = true;
        $('enrichment-preview-results').hidden = true;
    });
}
async function enrichmentImport(dryRun) {
    const file = $('enrichment-file').files[0];
    if (!file || !$('enrichment-date').value || !$('enrichment-batch').value || !$('enrichment-title').value.trim()) {
        $('enrichment-status').textContent = 'Выбери загрузку, документ, дату и CSV.';
        return;
    }
    if (!dryRun && enrichmentPreviewSignature !== enrichmentSignature()) {
        $('enrichment-status').textContent = 'Сначала проверь текущий файл и параметры.';
        return;
    }
    const previewButton = $('enrichment-preview');
    const saveButton = $('enrichment-commit');
    previewButton.disabled = true; saveButton.disabled = true;
    $('enrichment-status').textContent = dryRun ? 'Проверяем CSV и совпадения ИНН...' : 'Сохраняем подтвержденные строки...';
    try {
        const submitted=enrichmentSignature();
        const result = await api('/api/enrichment/csv', { method:'POST', body:enrichmentFormData(dryRun) });
        if(submitted!==enrichmentSignature())return;
        const box = $('enrichment-preview-results'); box.replaceChildren(); box.hidden = false;
        const p = document.createElement('p');
        p.textContent = `Загрузка № ${result.batch_id} · ${result.batch_snapshot_date}. Строк в файле ${result.file_rows}; найдено в выбранной загрузке ${result.matched}; не найдено ${result.unmatched}. Даты регистрации ${result.registration_dates}; суммы дохода ${result.income_values}.`;
        box.appendChild(p);
        const detail = document.createElement('p'); detail.textContent = result.note; box.appendChild(detail);
        if (!result.eligible_by_source_date) {
            const warn = document.createElement('p');
            warn.textContent = 'Документ датирован позже среза работодателей. Эти сведения нельзя применять для предсказания на дату прежнего среза.';
            box.appendChild(warn);
        }
        if (result.unmatched_inn_examples.length) {
            const unmatched = document.createElement('p');
            unmatched.textContent = 'Примеры отсутствующих ИНН: ' + result.unmatched_inn_examples.join(', ');
            box.appendChild(unmatched);
        }
        if (dryRun) {
            enrichmentPreviewSignature = enrichmentSignature();
            saveButton.disabled = Boolean(result.same_file_saved);
            $('enrichment-status').textContent = result.same_file_saved
                ? 'Этот файл уже сохранен. Повторная запись запрещена.'
                : 'Предварительная проверка выполнена. Для записи нажми «Подтвердить сохранение».';
        } else {
            enrichmentPreviewSignature = null;
            $('enrichment-status').textContent = `Импорт внешних сведений № ${result.import_id} сохранен. ФНС и ML-модели не изменены.`;
            await loadEnrichmentHistory();
        }
    } catch (error) {
        if (dryRun) enrichmentPreviewSignature = null;
        $('enrichment-status').textContent = error.message;
    } finally { previewButton.disabled = false; }
}
async function loadEnrichmentHistory() {
    const batch = $('enrichment-batch').value;
    const body = $('enrichment-history'); body.replaceChildren();
    if (!batch) return;
    try {
        const data = await api(`/api/enrichment/batches/${encodeURIComponent(batch)}`);
        if($('enrichment-batch').value!==batch)return;
        let role=authRoleV38;
        if(!role){try{role=(await api('/api/auth/whoami')).role;}catch(e){}}
        if($('enrichment-batch').value!==batch)return;
        for (const row of data.imports) {
            const tr = document.createElement('tr');
            for (const v of [row.import_id, `${row.source_code}: ${row.source_title} · загрузка № ${row.batch_id ?? batch}`, row.source_snapshot_date, row.matched, row.unmatched]) addCell(tr, v);
            const action=document.createElement('td');
            if(role==='admin'){const b=RC3.el('button','Привязать к другому срезу','secondary-button');b.type='button';b.addEventListener('click',async()=>{const target=prompt('Номер целевой загрузки. Исходный импорт останется в истории.');if(!target||!/^\d+$/.test(target))return;if(!confirm(`Скопировать импорт № ${row.import_id} в загрузку № ${target}?`))return;b.disabled=true;try{const result=await api(`/api/enrichment/imports/${row.import_id}/copy-to/${target}`,{method:'POST'});$('enrichment-status').textContent=`Импорт № ${result.import_id} добавлен в загрузку № ${target}; исходный импорт сохранен.`;}catch(e){$('enrichment-status').textContent=e.message;}finally{b.disabled=false;}});action.append(b);}tr.append(action);body.appendChild(tr);
        }
        if (!data.imports.length) {
            const tr = document.createElement('tr');const td=document.createElement('td');td.colSpan=6;
            td.textContent='Для выбранной загрузки внешних сведений пока нет.';tr.appendChild(td);body.appendChild(tr);
        }
    } catch (error) { $('enrichment-status').textContent = error.message; }
}
$('enrichment-preview').addEventListener('click', () => enrichmentImport(true));
$('enrichment-commit').addEventListener('click', () => enrichmentImport(false));
$('enrichment-refresh').addEventListener('click', loadEnrichmentHistory);
$('enrichment-batch').addEventListener('change', () => {
    enrichmentPreviewSignature=null;$('enrichment-commit').disabled=true;$('enrichment-status').textContent='Выбрана загрузка № '+$('enrichment-batch').value;loadEnrichmentHistory();
});


// V27. Read-only evaluation of documented enrichment, no automatic model replacement.
let enrichmentMLReadyBatch = null;
function enrichmentMLMetrics(report) {
    const box = $('enrichment-ml-metrics'); box.replaceChildren();
    const items = [
        ['Всего организаций', report.total_employers],
        ['Положительная численность', report.positive_count],
        ['Дата регистрации', report.eligible_registration],
        ['Доход прошлого года', report.eligible_income],
        ['Оба признака', report.paired_records],
        ['S1 / S2 / S3', `${report.paired_class_counts.S1} / ${report.paired_class_counts.S2} / ${report.paired_class_counts.S3}`],
        ['Поздние документы', report.excluded_later_source_organizations],
        ['Конфликтующие поля', report.conflicting_fields],
    ];
    for (const [label,value] of items) {
        const el = document.createElement('div'); el.className = 'dq-kpi';
        const strong = document.createElement('strong'); strong.textContent = String(value);
        const caption = document.createElement('span'); caption.textContent = label;
        el.append(strong,caption); box.appendChild(el);
    }
}
$('enrichment-ml-batch').addEventListener('change', () => {
    enrichmentMLReadyBatch = null;
    $('enrichment-ml-compare').disabled = true;
    $('enrichment-ml-output').hidden = true;
});
$('enrichment-ml-audit').addEventListener('click', async () => {
    const batch = $('enrichment-ml-batch').value;
    $('enrichment-ml-status').textContent = 'Проверяем доступность дополнительных признаков...';
    $('enrichment-ml-compare').disabled = true;
    $('enrichment-ml-results').hidden = true;
    try {
        const report = await api(`/api/enrichment-ml/batches/${encodeURIComponent(batch)}/readiness`);
        if($('enrichment-ml-batch').value!==batch)return;
        enrichmentMLMetrics(report);
        $('enrichment-ml-warning').textContent = `${report.readiness_note} ${report.limitations}`;
        $('enrichment-ml-output').hidden = false;
        enrichmentMLReadyBatch = report.ready ? String(batch) : null;
        $('enrichment-ml-compare').disabled = !report.ready;
        $('enrichment-ml-status').textContent = report.ready ? 'Данных достаточно для диагностической проверки.' : 'Расширенная модель пока не обучается. Нужны подтвержденные сведения по редким группам.';
    } catch (error) { $('enrichment-ml-status').textContent = error.message; }
});
$('enrichment-ml-compare').addEventListener('click', async () => {
    const batch = $('enrichment-ml-batch').value;
    if (enrichmentMLReadyBatch !== String(batch)) return;
    const button = $('enrichment-ml-compare'); button.disabled = true;
    $('enrichment-ml-status').textContent = 'Повторное обучение двух моделей в трех разбиениях...';
    try {
        const result = await api(`/api/enrichment-ml/batches/${encodeURIComponent(batch)}/compare`, { method:'POST' });
        if($('enrichment-ml-batch').value!==batch)return;
        const body = $('enrichment-ml-table'); body.replaceChildren();
        RC3.put('rc3-enrichment-bars',RC3.bars('Macro F1 · одинаковые разбиения',[{name:'Базовая модель',value:result.models.baseline.macro_f1},{name:'Расширенная модель',value:result.models.enriched.macro_f1,color:'#13867e'}]),body.closest('.table-wrap'));
        for (const [key, name] of [['baseline','Без дополнительных признаков'], ['enriched','С датой регистрации и доходом']]) {
            const m = result.models[key]; const row = document.createElement('tr');
            for (const value of [name,m.macro_f1,m.macro_f1_std,m.balanced_accuracy,m.recall_s2,m.recall_s3]) addCell(row, value);
            body.appendChild(row);
        }
        $('enrichment-ml-note').textContent = `${result.note} Разность Macro F1: ${result.macro_f1_difference}.`;
        $('enrichment-ml-results').hidden = false;
        $('enrichment-ml-status').textContent = 'Диагностический эксперимент выполнен без сохранения модели.';
    } catch (error) { $('enrichment-ml-status').textContent = error.message; }
    finally { button.disabled = enrichmentMLReadyBatch !== String(batch); }
});


// V28. Real, user-confirmed B2B/payroll outcomes; never auto-create labels.
$('outcome-status').addEventListener('change', () => {
    const finished = $('outcome-status').value !== 'CONTACTED';
    $('outcome-result-date').disabled = !finished;
    if (!finished) $('outcome-result-date').value = '';
});
function rc3ControlCRM(){return $('rc3-crm-mode').value==='control';}
async function rc3CrmInns(){const batch=$('outcome-batch').value,list=$('rc3-crm-inns');list.replaceChildren();if(!batch)return;try{const r=await api(`/api/employers?batch_id=${batch}`);if($('outcome-batch').value!==batch)return;for(const e of r.employers){const o=RC3.el('option');o.value=e.inn;o.label=e.name;list.append(o);}}catch(e){}}
$('outcome-batch').addEventListener('change', () => { $('outcome-report').hidden = true;rc3CrmInns(); });
$('rc3-crm-mode').addEventListener('change',()=>{$('outcome-save').textContent=rc3ControlCRM()?'Сохранить контрольное обращение':'Сохранить документированное обращение';$('outcome-report').hidden=true;$('outcome-finish-id').value='';$('outcome-status-text').textContent=rc3ControlCRM()?'Изолированный контрольный журнал.':'Документированные записи и импортированные пакеты.';loadBusinessOutcomes();});
$('outcome-inn').addEventListener('focus',rc3CrmInns);
async function loadBusinessOutcomes() {
    const id = $('outcome-batch').value;
    if (!id) return;
    $('outcome-status-text').textContent = 'Читаем журнал обращений...';
    try {
        const control=rc3ControlCRM();let result;
        if(control){const rows=await api(`/api/business-outcomes/control/batches/${id}`);const stats=Object.fromEntries(['B2B','PAYROLL'].map(k=>[k,{CONTACTED:0,WON:0,LOST:0,demo:0,eligible_labeled:0}]));for(const row of rows){stats[row.scenario][row.status]++;stats[row.scenario].demo++;row.is_demo=true;row.feature_snapshot_precedes_contact=true;}result={rows,by_scenario:stats,displayed_by_scenario:stats,note:'Изолированные контрольные операции; не включены в банковскую историю и модели.'};}else result=await api(`/api/business-outcomes/batches/${encodeURIComponent(id)}`);
        if(rc3ControlCRM()!==control||$('outcome-batch').value!==id)return;
        const tbody = $('outcome-rows'); tbody.replaceChildren();
        for (const r of result.rows) {
            const tr = document.createElement('tr');
            for (const val of [r.outcome_id,r.inn,r.scenario,r.contact_date,RC3.label(r.status),r.result_date || 'Ожидается',r.feature_snapshot_precedes_contact ? 'Да' : 'Нет',r.is_demo?'Контрольный набор':'Введено пользователем',r.document_ref]) {
                addCell(tr,val);
            }
            tbody.appendChild(tr);
        }
        const stats = result.displayed_by_scenario||result.by_scenario;
        const part = key => `${key}: в работе ${stats[key].CONTACTED}, успехов ${stats[key].WON}, отказов ${stats[key].LOST}, контрольных ${stats[key].demo}. Неконтрольных с допустимым срезом: ${result.by_scenario[key].eligible_labeled}`;
        $('outcome-metrics').textContent = [part('B2B'),part('PAYROLL')].join('. ');
        $('outcome-note').textContent = result.note;
        const crmRows=['B2B','PAYROLL'].flatMap(key=>['WON','LOST','CONTACTED'].map(status=>({name:key+' · '+RC3.label(status),value:stats[key][status],color:status==='WON'?'#13867e':status==='LOST'?'#879bad':'#c6a05c'})));
        RC3.put('rc3-crm-chart',RC3.bars('Состав показанных обращений',crmRows,Math.max(1,...crmRows.map(x=>x.value))),$('outcome-rows').closest('.table-wrap'));
        $('outcome-report').hidden = false;
        $('outcome-status-text').textContent = result.rows.length ? 'Журнал получен.' : 'В выбранной загрузке обращений пока нет.';
    } catch (err) { $('outcome-status-text').textContent = err.message; }
}
$('outcome-refresh').addEventListener('click', loadBusinessOutcomes);
$('outcome-save').addEventListener('click', async () => {
    const btn = $('outcome-save'); btn.disabled = true;
    $('outcome-status-text').textContent = 'Проверяем и сохраняем обращение...';
    try {
        const payload = {
            batch_id:Number($('outcome-batch').value),inn:$('outcome-inn').value.trim(),
            scenario:$('outcome-scenario').value,contact_date:$('outcome-contact-date').value,
            status:$('outcome-status').value,
            result_date:$('outcome-status').value === 'CONTACTED' ? null : ($('outcome-result-date').value || null),
            document_ref:$('outcome-document').value.trim(),
        };
        if(!rc3ControlCRM()&&!confirm('Подтвердите, что обращение реальное и имеется документ-основание.'))return;
        const result = await api(rc3ControlCRM()?'/api/business-outcomes/control':'/api/business-outcomes', {method:'POST',
            headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
        await loadBusinessOutcomes();
        $('outcome-status-text').textContent = `Обращение № ${result.outcome_id} сохранено. ${result.note??"Контрольный режим."}`;
    } catch (err) { $('outcome-status-text').textContent = err.message; }
    finally { btn.disabled = false; }
});

$('outcome-finish').addEventListener('click', async () => {
    const btn = $('outcome-finish'); btn.disabled = true;
    try {
        const id = Number($('outcome-finish-id').value);
        if (!Number.isInteger(id) || id <= 0) throw new Error('Укажи номер обращения из журнала.');
        if(!rc3ControlCRM()&&!confirm('Зафиксировать документированный банковский исход?'))return;
        const result = await api(`/api/business-outcomes/${rc3ControlCRM()?'control/':''}${id}/complete`, {
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({status:$('outcome-finish-status').value,
                result_date:$('outcome-finish-date').value,
                document_ref:$('outcome-finish-document').value.trim()})});
        await loadBusinessOutcomes();
        $('outcome-status-text').textContent = `Итог обращения № ${result.outcome_id} зафиксирован.`;
    } catch (err) { $('outcome-status-text').textContent = err.message; }
    finally { btn.disabled = false; }
});


// V29. Read-only readiness of verified business outcomes.
$('outcome-readiness-batch').addEventListener('change', () => {
    $('outcome-readiness-result').hidden = true;
    $('outcome-readiness-status').textContent = '';
});
$('outcome-readiness-check').addEventListener('click', async () => {
    const id = $('outcome-readiness-batch').value;
    if (!id) return;
    const button = $('outcome-readiness-check'); button.disabled = true;
    $('outcome-readiness-status').textContent = 'Проверяем подтвержденные исходы...';
    try {
        const data = await api(`/api/outcome-readiness/batches/${encodeURIComponent(id)}`);
        const body = $('outcome-readiness-rows'); body.replaceChildren();
        const details = $('outcome-readiness-explanations'); details.replaceChildren();
        for (const [scenario,label] of [['B2B','B2B'],['PAYROLL','Зарплатный проект']]) {
            const r=data.by_scenario[scenario]; const tr=document.createElement('tr');
            for (const v of [label,r.contacts,r.pending,r.confirmed_won,r.confirmed_lost,
                r.independent_labeled,r.calendar_months,r.thresholds_met ? 'Выполнен' : 'Не выполнен']) addCell(tr,v);
            body.appendChild(tr);
            const h = document.createElement('h3'); h.textContent = label; details.appendChild(h);
            const p = document.createElement('p');
            p.textContent = `Исключено из-за даты среза или документов: ${r.excluded_without_eligible_snapshot_or_evidence}. Повторных работодателей: ${r.repeated_employers}. ${r.reasons.join(' ')}`;
            details.appendChild(p);
        }
        $('outcome-readiness-note').textContent = data.method_note;
        $('outcome-readiness-result').hidden = false;
        $('outcome-readiness-status').textContent = 'Аудит завершен. Модели не обучались.';
    } catch (error) { $('outcome-readiness-status').textContent = error.message; }
    finally { button.disabled = false; }
});


// V30. Read-only temporal holdout audit for documented business outcomes.
$('outcome-temporal-batch').addEventListener('change', () => {
    $('outcome-temporal-result').hidden = true;
    $('outcome-temporal-status').textContent = '';
});
$('outcome-temporal-check').addEventListener('click', async () => {
    const id = $('outcome-temporal-batch').value;
    if (!id) return;
    const btn = $('outcome-temporal-check'); btn.disabled = true;
    $('outcome-temporal-status').textContent = 'Проверка хронологии обращений...';
    try {
        const data=await api(`/api/outcome-temporal/batches/${encodeURIComponent(id)}`);
        const body=$('outcome-temporal-rows'); body.replaceChildren();
        const details=$('outcome-temporal-details'); details.replaceChildren();
        for (const [scenario,label] of [['B2B','B2B'], ['PAYROLL','Зарплатный проект']]) {
            const r=data.by_scenario[scenario];
            const tr=document.createElement('tr');
            for (const item of [label,r.unique_employers,r.months,r.cutoff_test_month || 'Нет',
                `${r.train.count} (${r.train.won} / ${r.train.lost})`,
                `${r.test.count} (${r.test.won} / ${r.test.lost})`,
                r.preliminary_split_possible ? 'Выполнен' : 'Не выполнен']) addCell(tr,item);
            body.appendChild(tr);
            const h=document.createElement('h3'); h.textContent=label; details.appendChild(h);
            const p=document.createElement('p');
            p.textContent=`Всего обращений: ${r.contacts}. Исключения: ${Object.entries(r.excluded).map(([k,v]) => `${k}: ${v}`).join('; ')}. ${Object.entries(r.checks).filter(([k,v]) => !v).map(([k]) => k).join(', ') || 'Числовые пороги выполнены, требуется ручная проверка.'}`;
            details.appendChild(p);
        }
        $('outcome-temporal-note').textContent=data.note;
        $('outcome-temporal-result').hidden=false;
        $('outcome-temporal-status').textContent='Аудит готов. Никакие модели не обучались.';
    } catch (err) { $('outcome-temporal-status').textContent=err.message; }
    finally { btn.disabled=false; }
});


// V31. Preliminary, read-only candidate dataset audit.
$('outcome-dataset-batch').addEventListener('change', () => {
    $('outcome-dataset-result').hidden = true;
    $('outcome-dataset-status').textContent = '';
});
$('outcome-dataset-check').addEventListener('click', async () => {
    const id = $('outcome-dataset-batch').value;
    if (!id) return;
    const button = $('outcome-dataset-check'); button.disabled = true;
    $('outcome-dataset-status').textContent = 'Проверка доступных наблюдений...';
    try {
        const data = await api(`/api/outcome-dataset/batches/${encodeURIComponent(id)}`);
        const tbody = $('outcome-dataset-rows'); tbody.replaceChildren();
        const details = $('outcome-dataset-details'); details.replaceChildren();
        const checkNames = {
            three_months:'Обращения как минимум за 3 месяца',
            train_at_least_60:'Не менее 60 обучающих наблюдений',
            test_at_least_20:'Не менее 20 проверочных наблюдений',
            train_both_classes_at_least_10:'В обучении не менее 10 исходов каждого класса',
            test_both_classes_at_least_5:'В проверке не менее 5 исходов каждого класса'
        };
        for (const [scenario, label] of [['B2B','B2B'], ['PAYROLL','Зарплатный проект']]) {
            const r = data.by_scenario[scenario];
            const tr=document.createElement('tr');
            for (const value of [label, r.qualified_unique,
                `${r.train.count} (${r.train.won} / ${r.train.lost})`,
                `${r.test.count} (${r.test.won} / ${r.test.lost})`,
                r.test_month || 'Нет', r.thresholds_met ? 'Выполнены*' : 'Не выполнены']) addCell(tr,value);
            tbody.appendChild(tr);
            const h=document.createElement('h3');h.textContent=label;details.appendChild(h);
            const p=document.createElement('p');
            const failed=Object.entries(r.checks).filter(([_, ok])=>!ok).map(([k])=>checkNames[k] || k);
            p.textContent=`Обращений ${r.contacts}. Исключено по причинам: ${Object.entries(r.excluded).map(([k,v])=>`${k}: ${v}`).join('; ') || 'нет'}. ${failed.length ? 'Не выполнено: '+failed.join('; ') : 'Числовые критерии выполнены, требуется проверка достоверности источников.'}`;
            details.appendChild(p);
        }
        $('outcome-dataset-note').textContent=data.note;
        $('outcome-dataset-result').hidden=false;
        $('outcome-dataset-status').textContent='Предварительная выборка проверена. Модель не обучалась.';
    } catch (error) { $('outcome-dataset-status').textContent=error.message; }
    finally {button.disabled=false;}
});


// V32. Explicit two-stage intake of real CRM history.
let outcomeCsvPreview = null;
const resetOutcomeCsv = () => {
    outcomeCsvPreview = null;
    $('outcome-csv-commit').disabled = true;
    $('outcome-csv-confirm').checked = false;
    $('outcome-csv-summary').hidden = true;
    $('outcome-csv-status').textContent = '';
};
$('outcome-csv-batch').addEventListener('change', resetOutcomeCsv);
$('outcome-csv-file').addEventListener('change', resetOutcomeCsv);
$('outcome-csv-kind-demo').addEventListener('change', resetOutcomeCsv);
$('outcome-csv-kind-real').addEventListener('change', resetOutcomeCsv);
$('outcome-csv-confirm').addEventListener('change', () => {
    $('outcome-csv-commit').disabled = !(outcomeCsvPreview && $('outcome-csv-confirm').checked);
});
async function uploadOutcomeCsv(dryRun) {
    const file = $('outcome-csv-file').files[0];
    const batch = $('outcome-csv-batch').value;
    if (!file || !batch) throw new Error('Выбери загрузку работодателей и CSV-файл.');
    if (!dryRun && !($('outcome-csv-confirm').checked && outcomeCsvPreview)) {
        throw new Error('Сначала проверь файл и подтверди происхождение обращений.');
    }
    const data = new FormData();
    data.append('batch_id', batch);
    data.append('dry_run', dryRun ? 'true' : 'false');
    data.append('is_demo', $('outcome-csv-kind-demo').checked ? 'true' : 'false');
    data.append('confirmed_real', !dryRun && $('outcome-csv-kind-real').checked && $('outcome-csv-confirm').checked ? 'true' : 'false');
    data.append('file', file);
    return api('/api/outcome-csv/import', {method:'POST', body:data});
}
$('outcome-csv-preview').addEventListener('click', async () => {
    const btn=$('outcome-csv-preview');btn.disabled=true;resetOutcomeCsv();
    $('outcome-csv-status').textContent='Проверяем CSV без сохранения...';
    try {
        const r=await uploadOutcomeCsv(true); outcomeCsvPreview=r;
        $('outcome-csv-summary').textContent=`Строк ${r.rows}; B2B ${r.scenarios.B2B}; зарплатные проекты ${r.scenarios.PAYROLL}; ожидание ${r.statuses.CONTACTED}; успех ${r.statuses.WON}; отказ ${r.statuses.LOST}. Срез ФНС позже обращения в ${r.snapshot_later_than_contact} случаях. ${r.note}`;
        $('outcome-csv-summary').hidden=false;
        $('outcome-csv-status').textContent='Предварительная проверка успешна. Выбери режим импорта и подтверди его.';
    } catch(err) {$('outcome-csv-status').textContent=err.message;}
    finally {btn.disabled=false;}
});
$('outcome-csv-commit').addEventListener('click', async () => {
    const btn=$('outcome-csv-commit');btn.disabled=true;
    $('outcome-csv-status').textContent='Сохраняем обращения...';
    try {
        const r=await uploadOutcomeCsv(false);
        $('outcome-csv-status').textContent=`Импорт № ${r.import_id}: сохранено ${r.saved} обращений (${r.is_demo ? "УЧЕБНЫЙ, исключен из ML" : "документированный, требует проверки происхождения"}).`;
        await refreshOutcomeCsvAudit();
        outcomeCsvPreview=null;
        $('outcome-csv-confirm').checked=false;
    } catch(err) {$('outcome-csv-status').textContent=err.message;}
});


// V33. Read-only provenance audit of actual batch imports.
async function refreshOutcomeCsvAudit() {
    const status = $('outcome-csv-audit-status');
    const body = $('outcome-csv-audit-rows');
    body.replaceChildren();
    const batch = $('outcome-csv-batch').value;
    if (!batch) {status.textContent='Выбери загрузку.';return;}
    status.textContent='Получаем реестр пакетов...';
    try {
        const data=await api(`/api/outcome-csv/audit?batch_id=${encodeURIComponent(batch)}`);
        status.textContent=data.imports.length ? `Пакетов: ${data.imports.length}. ${data.note}` : 'Для выбранной загрузки пакетных импортов пока нет.';
        for (const r of data.imports) {
            const tr=document.createElement('tr');
            for (const value of [r.import_id, r.created_at || '',r.records,r.b2b,r.payroll,r.linked_records,(r.is_demo ? 'Учебный' : 'Документированный'),({UNREVIEWED:'Не проверен',REVIEWED:'Просмотрены оператором',REJECTED:'Отклонен'})[r.review_decision] || 'Не проверен',r.reviewed_by || (r.review_decision === 'UNREVIEWED' ? 'Нет решения' : 'Не установлен'),r.sha256.slice(0,16)+'…']) {
                const td=document.createElement('td');td.textContent=String(value);tr.appendChild(td);
            }
            tr.title=`SHA-256: ${r.sha256}`;
            body.appendChild(tr);
        }
    } catch(e) {status.textContent=e.message;}
}
// V36. Explicit, one-time operator review; never claim automatic authenticity.
$('outcome-source-review-save').addEventListener('click', async () => {
    const status=$('outcome-source-review-status');
    const button=$('outcome-source-review-save');
    const batch=Number($('outcome-csv-batch').value);
    const id=Number($('outcome-source-review-id').value);
    const evidence=$('outcome-source-review-ref').value.trim();
    if (!batch || !Number.isSafeInteger(id) || id<=0 || evidence.length<5) {
        status.textContent='Укажи загрузку, номер импорта и основание длиной от 5 символов.';return;
    }
    button.disabled=true;
    try {
        const result=await api(`/api/outcome-csv/audit/${encodeURIComponent(id)}/review`,{
            method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({batch_id:batch,decision:$('outcome-source-review-decision').value,evidence_ref:evidence})
        });
        status.textContent=`Решение по импорту № ${result.import_id} записано. ${result.note}`;
        await refreshOutcomeCsvAudit();
    } catch(e) {status.textContent=e.message;}
    finally {button.disabled=false;}
});
$('outcome-csv-audit-refresh').addEventListener('click', refreshOutcomeCsvAudit);
$('outcome-csv-batch').addEventListener('change', () => {
    $('outcome-csv-audit-rows').replaceChildren();
    $('outcome-csv-audit-status').textContent='Выбрана другая загрузка. Обнови журнал.';
});

// V34. Conservative read-only feature timing audit.
$('outcome-feature-timing-batch').addEventListener('change', () => {
    $('outcome-feature-timing-result').hidden = true;
    $('outcome-feature-timing-status').textContent = '';
});
$('outcome-feature-timing-check').addEventListener('click', async () => {
    const id = $('outcome-feature-timing-batch').value;
    if (!id) return;
    const btn = $('outcome-feature-timing-check');
    btn.disabled = true;
    $('outcome-feature-timing-status').textContent = 'Проверяем даты и признаки...';
    try {
        const data = await api(`/api/outcome-feature-timing/batches/${encodeURIComponent(id)}`);
        const tbody = $('outcome-feature-timing-rows'); tbody.replaceChildren();
        const details = $('outcome-feature-timing-issues'); details.replaceChildren();
        const labels = {
            snapshot_after_contact:'Срез позже обращения', region_missing:'Не указан регион',
            okved_missing:'Не указан ОКВЭД', invalid_result_date:'Некорректная дата результата',
            missing_outcome_evidence:'Нет документа результата',
            outcome_pending:'Решение ожидается', unknown_status:'Неизвестный статус'
        };
        for (const [scenario, title] of [['B2B','B2B'],['PAYROLL','Зарплатный проект']]) {
            const result = data.by_scenario[scenario];
            const tr = document.createElement('tr');
            for (const val of [title, result.events, result.snapshot_not_after_contact,
                 result.with_region, result.with_okved, 'Нет']) addCell(tr,val);
            tbody.appendChild(tr);
            const p = document.createElement('p');
            const issueList = Object.entries(result.issues).map(([key,count]) =>
                `${labels[key] || key}: ${count}`).join('; ');
            p.textContent = `${title}. ${issueList || 'Замечаний по датам и заполненности нет.'}`;
            details.appendChild(p);
        }
        $('outcome-feature-timing-note').textContent = data.note;
        $('outcome-feature-timing-result').hidden = false;
        $('outcome-feature-timing-status').textContent = 'Диагностика завершена. Обучение не запускалось.';
    } catch (err) { $('outcome-feature-timing-status').textContent = err.message; }
    finally { btn.disabled = false; }
});


// V39. Administrator-only, read-only action audit.
$('operator-audit-v39-refresh').addEventListener('click', async () => {
    const button = $('operator-audit-v39-refresh');
    const status = $('operator-audit-v39-status');
    const body = $('operator-audit-v39-rows');
    button.disabled = true;
    body.replaceChildren();
    status.textContent = 'Получаем журнал действий...';
    try {
        const result = await api('/api/operator-audit/recent?limit=50');
        for (const item of result.items) {
            const tr = document.createElement('tr');
            for (const value of [item.audit_id, item.started_at, item.actor, item.role,
                item.http_method, item.route,
                ({STARTED:'Итог не подтвержден',COMPLETED:'Завершено',FAILED:'Ошибка'})[item.outcome] || item.outcome,
                item.http_status]) addCell(tr, value);
            body.appendChild(tr);
        }
        status.textContent = result.items.length
            ? `Записей: ${result.items.length}. Список доступен только администратору.`
            : 'Записей пока нет. Проверь, что ACTION_AUDIT_ENABLED=true.';
    } catch (error) {status.textContent = error.message;}
    finally {button.disabled = false;}
});


// V41. Employer-level history. No inferred or forecast observations.
$('timeline-check').addEventListener('click', async () => {
    const inn = $('timeline-inn').value.trim();
    const btn = $('timeline-check');
    $('timeline-result').hidden = true;
    if (!/^\d{10}$/.test(inn)) {
        $('timeline-status').textContent = 'Введите 10 цифр ИНН юридического лица.';
        return;
    }
    btn.disabled = true;
    $('timeline-status').textContent = 'Поиск по завершенным загрузкам...';
    try {
        const result = await api(`/api/history-audit/employer/${encodeURIComponent(inn)}`);
        $('timeline-name').textContent = `${result.name} · ИНН ${result.inn}`;
        $('timeline-metrics').replaceChildren(
            historyMetric('Срезов', result.snapshot_count),
            historyMetric('Отчетных лет', result.distinct_year_count),
            historyMetric('Лет с противоречиями', result.conflicting_year_count),
            historyMetric('Наблюдаемых изменений', result.transitions.length)
        );
        const years = $('timeline-years'); years.replaceChildren();
        for (const y of result.reporting_years) {
            const tr = document.createElement('tr');
            for (const v of [y.employee_year, y.conflict ? 'Противоречивые данные' : y.employee_count,
                              y.segment || 'Не определен', y.publications,
                              y.conflict ? 'Требуется проверка' : y.publications > 1 ? 'Повторные публикации' : 'Один срез']) addCell(tr, v);
            years.append(tr);
        }
        const changes = $('timeline-transitions'); changes.replaceChildren();
        for (const t of result.transitions) {
            const tr = document.createElement('tr');
            for (const v of [`${t.from_year} → ${t.to_year}`, t.from_count, t.to_count,
                             t.delta > 0 ? `+${t.delta}` : t.delta,
                             `${t.from_segment} → ${t.to_segment}`,
                             t.consecutive_years ? 'Соседние отчетные годы' : 'Есть пропуск годов']) addCell(tr, v);
            changes.append(tr);
        }
        const snaps = $('timeline-snapshots'); snaps.replaceChildren();
        for (const v of result.snapshots) {
            const tr = document.createElement('tr');
            for (const cell of [v.batch_id, v.snapshot_date, v.employee_year ?? 'Нет данных',
                                v.employee_count ?? 'Нет данных', v.segment]) addCell(tr, cell);
            snaps.append(tr);
        }
        const points=result.reporting_years.filter(y=>!y.conflict&&y.employee_count!=null);
        if(points.length){RC3.put('rc3-timeline-plot',RC3.line('Численность по отчетным годам',points.map(y=>y.employee_year),[{name:'Сотрудников',values:points.map(y=>y.employee_count)}]),years.closest('.table-wrap'));}
        else $('rc3-timeline-plot')?.remove();
        $('timeline-note').textContent = result.note;
        $('timeline-result').hidden = false;
        $('timeline-status').textContent = result.distinct_year_count
            ? `Найдено ${result.snapshot_count} срезов и ${result.distinct_year_count} отчетных лет.`
            : `Найдено ${result.snapshot_count} срезов, но сопоставимой численности за отчетные годы нет.`;
    } catch (error) { $('timeline-status').textContent = error.message; }
    finally { btn.disabled = false; }
});


// V43. Readiness reports describe the next useful action instead of repeating every threshold.
function forecastAdvice(kind, data) {
    const node=$(`forecast-v42-${kind}-advice`);
    node.replaceChildren();
    const headline=document.createElement('strong');
    const explanation=document.createElement('p');
    const next=document.createElement('p');
    if (data.training_allowed) {
        headline.textContent='Данные подходят для предварительного эксперимента';
        explanation.textContent='Временные условия проверены. Результат еще не подтверждает качество на будущих организациях.';
        next.textContent='Следующий шаг. Сравните модели на отложенном периоде.';
    } else if (kind==='transitions' && data.source_type==='local_fns_research') {
        if (data.panel_employers > 0) {
            headline.textContent='Историческая панель ФНС подключена';
            explanation.textContent=`В панели ${data.panel_employers} работодателей. Предварительных последовательностей для обучения ${data.candidate_train_examples}, для проверки ${data.candidate_test_examples}.`;
            next.textContent='Обучение пока заблокировано. Архивы частично просмотрены, даты доступности признаков требуют независимого подтверждения.';
        } else {
            headline.textContent='Историческую панель ФНС не удалось проверить';
            explanation.textContent='Проверьте panel.csv и provenance.json в каталоге data/historical_cohort.';
            next.textContent='После восстановления файлов повторите проверку истории.';
        }
    } else if (kind==='transitions') {
        if (data.eligible_samples === 0) {
            headline.textContent='Пока нет исторических последовательностей для обучения';
            explanation.textContent=`Обнаружено ${data.duplicate_publications_ignored} повторных публикаций за те же отчетные годы. Они не заменяют изменения численности во времени.`;
            next.textContent='Следующий шаг. Добавьте сопоставимые архивные срезы ФНС за разные отчетные годы по тем же ИНН. После этого повторите проверку.';
        } else {
            headline.textContent=`Найдено ${data.eligible_samples} исторических примеров, но эксперимент пока недоступен`;
            explanation.textContent=`Обучающая часть: ${data.split.train_count}, отложенная: ${data.split.test_count}. Проверьте последовательность лет и даты публикации исходных значений.`;
            next.textContent='Следующий шаг. Пополните недостаточные периоды и подтвердите происхождение исторических признаков.';
        }
    } else if (data.total_eligible === 0) {
        headline.textContent='Нет подтвержденной истории подключений для обучения';
        explanation.textContent='ФНС не публикует исходы банковских предложений. Учебные обращения намеренно исключены из ML.';
        next.textContent='Следующий шаг. При наличии законного доступа загрузите реальные исходы WON и LOST, проверьте документы и даты публикации признаков. Без CRM обучение недоступно.';
    } else {
        headline.textContent=`Найдено ${data.total_eligible} пригодных банковских исходов, но выборки недостаточно`;
        explanation.textContent=`Подключений: ${data.successes}, отказов: ${data.refusals}. Необходимо разделение по времени и оба класса в обучении и тесте.`;
        next.textContent='Следующий шаг. Проверьте полноту CRM-истории и доступность признаков до контакта.';
    }
    node.append(headline, explanation, next);
}
function v42SummaryBox(label, value) {
    const node=document.createElement('div');node.className='metric';
    const title=document.createElement('div');title.className='muted';title.textContent=label;
    const number=document.createElement('strong');number.textContent=String(value);
    node.append(title, number);return node;
}
function v42Reasons(id, reasons) {
    const node=$(id);node.replaceChildren();
    for(const reason of [...new Set(reasons)]) {
        const p=document.createElement('p');p.textContent=reason;node.appendChild(p);
    }
}
function v42Metrics(id, items) {
    const node=$(id);node.replaceChildren();
    for(const [name,value] of items)node.appendChild(v42SummaryBox(name,value));
}
async function v42Readiness(kind) {
    const button=$(`forecast-v42-${kind}-check`);
    const status=$(`forecast-v42-${kind}-status`);
    const result=$(`forecast-v42-${kind}-result`);
    const run=$(`forecast-v42-${kind}-run`);
    result.hidden=true;run.disabled=true;button.disabled=true;
    status.textContent='Проверяем данные...';
    try {
        const data=await api(`/api/v42/${kind==='transitions'?'transition':'payroll'}-readiness`);
        const reasons=kind==='transitions'?data.split.reasons:[...data.blockers,...(data.source_limitations||[])];
        if(kind==='transitions') {
            if(data.source_type==='local_fns_research') {
                v42Metrics('forecast-v42-transitions-metrics',[
                    ['Исторических примеров после проверки',data.eligible_samples],
                    ['Работодателей с последовательностями',data.unique_employers],
                    ['Работодателей в панели',data.panel_employers],
                    ['Потенциальных примеров обучения',data.candidate_train_examples],
                    ['Потенциальных примеров проверки',data.candidate_test_examples],
                ]);
            } else {
                v42Metrics('forecast-v42-transitions-metrics',[
                    ['Исторических примеров',data.eligible_samples],
                    ['Работодателей',data.unique_employers],
                    ['Повторных публикаций',data.duplicate_publications_ignored]
                ]);
            }
        } else {
            v42Metrics('forecast-v42-payroll-metrics',[
                ['Пригодных исходов',data.total_eligible],
                ['Подключений',data.successes],['Отказов',data.refusals]
            ]);
        }
        forecastAdvice(kind,data);
        v42Reasons(`forecast-v42-${kind}-reasons`,reasons.length?reasons:['Формальные условия выполнены.']);
        run.disabled=!data.training_allowed;
        status.textContent=data.training_allowed?'Доступен исследовательский эксперимент.':'Показана диагностика, модель не обучалась.';
        result.hidden=false;
    } catch(e) { status.textContent=e.message; }
    finally {button.disabled=false;}
}
async function v42Run(kind) {
    const status=$(`forecast-v42-${kind}-status`);
    const button=$(`forecast-v42-${kind}-run`);button.disabled=true;
    try {
        const response=await api(`/api/v42/${kind==='transitions'?'transition':'payroll'}-experiment`);
        const output=$(`forecast-v42-${kind}-scores`);output.replaceChildren();
        for(const score of response.scores){
            const p=document.createElement('p');
            p.textContent=`${score.model}: Macro F1 ${score.macro_f1}; Balanced accuracy ${score.balanced_accuracy}`;
            output.appendChild(p);
        }
        status.textContent='Исследовательское сравнение завершено. Модель не сохранена.';
    } catch(e) {status.textContent=e.message;}
    finally{button.disabled=false;}
}
$('forecast-v42-transitions-check').addEventListener('click', () => v42Readiness('transitions'));
$('forecast-v42-payroll-check').addEventListener('click', () => v42Readiness('payroll'));
$('forecast-v42-transitions-run').addEventListener('click', () => v42Run('transitions'));
$('forecast-v42-payroll-run').addEventListener('click', () => v42Run('payroll'));


// Separate synthetic bank demos. No real bank records or INNs enter this route.
async function runBankDemo(scenario) {
    const status=$('bank-demo-status');
    const metrics=$('bank-demo-metrics');
    const chart=$('bank-demo-chart');
    const section=$('bank-demo-result');
    const buttons=[$('bank-demo-payroll-run'),$('bank-demo-b2b-run')];
    buttons.forEach(b=>{b.disabled=true;});
    section.hidden=true;
    status.textContent='Обучаем модели на искусственных примерах...';
    try {
        const result=await api(`/api/bank-demo/${scenario}/experiment`);
        if(result.origin!=='SYNTHETIC_GENERATED' || result.synthetic_only!==true) {
            throw new Error('Получен неожиданный тип исследовательских данных.');
        }
        metrics.replaceChildren();
        metrics.append(
            v42SummaryBox('Учебных записей',result.dataset_size),
            v42SummaryBox('Обучение',result.train_count),
            v42SummaryBox('Проверка',result.test_count));
        chart.replaceChildren();
        for(const item of result.scores) {
            const container=document.createElement('div');container.className='bank-demo-model';
            const heading=document.createElement('div');heading.className='bank-demo-label';
            const name=document.createElement('strong');name.textContent=item.model;
            const number=document.createElement('span');number.textContent=`Macro F1 ${item.macro_f1.toFixed(3)} · Balanced Accuracy ${item.balanced_accuracy.toFixed(3)}`;
            heading.append(name,number);
            const track=document.createElement('div');track.className='bank-demo-track';
            const fill=document.createElement('span');fill.style.width=`${Math.min(100,Math.max(0,item.macro_f1*100))}%`;
            track.appendChild(fill);
            container.append(heading,track);
            chart.appendChild(container);
        }
        $('bank-demo-limitations').textContent=result.limitations;
        section.hidden=false;
        status.textContent=`Сравнение для ${scenario==='PAYROLL'?'зарплатного направления':'B2B'} выполнено. Это только учебный эксперимент.`;
    } catch(error) {
        status.textContent=error.message;
    } finally {
        buttons.forEach(b=>{b.disabled=false;});
    }
}
$('bank-demo-payroll-run').addEventListener('click',()=>runBankDemo('PAYROLL'));
$('bank-demo-b2b-run').addEventListener('click',()=>runBankDemo('B2B'));

// Compact task workspace for long screens. All original cards and API handlers
// stay mounted: only the currently selected task is displayed.
function setupTaskWorkspace(pageId) {
    const page=document.getElementById(pageId);
    if(!page || page.dataset.workspaceReady==='true')return;
    const cards=[...page.children].filter(node=>node.classList?.contains('card'));
    if(cards.length<4)return;
    page.dataset.workspaceReady='true';
    const toolbar=document.createElement('div');toolbar.className='task-workspace';
    const heading=document.createElement('div');heading.className='task-workspace-title';
    const title=document.createElement('strong');title.textContent='Выберите задачу';
    const subtitle=document.createElement('span');subtitle.textContent='Рабочее пространство показывает один инструмент за раз. Остальные доступны через переключатель.';
    heading.append(title,subtitle);
    const label=document.createElement('label');label.className='task-workspace-select-label';
    const select=document.createElement('select');select.className='task-workspace-select';
    select.setAttribute('aria-label','Текущий инструмент раздела');
    cards.forEach((card,i)=>{
        const opt=document.createElement('option');opt.value=String(i);
        const h=card.querySelector('h2, h3');opt.textContent=h?.textContent?.trim().replace(/^\d+\.\s*/, '')||`Инструмент ${i+1}`;
        select.appendChild(opt);
    });
    label.appendChild(select);
    toolbar.append(heading,label);
    const pageHeading=page.querySelector('.page-heading');
    (pageHeading||page).insertAdjacentElement('afterend',toolbar);
    function show(index) {
        cards.forEach((card,i)=>{card.hidden=i!==index;});
        select.value=String(index);
        toolbar.dataset.currentTask=String(index);
    }
    select.addEventListener('change',()=>show(Number(select.value)));
    show(0);
    page.showWorkspaceTask=(targetId)=>{
        const index=cards.findIndex(card=>card.id===targetId || card.contains(document.getElementById(targetId)));
        if(index>=0){show(index);toolbar.scrollIntoView({block:'start',behavior:'smooth'});}
    };
}
setupTaskWorkspace('page-history-audit');


// Read-only research status; never assumes that FNS archives were downloaded.
async function showFNSResearchStatus() {
    const status=$('fns-research-status');
    const button=$('fns-research-refresh');
    const results=$('fns-research-results');
    button.disabled=true;
    status.textContent='Проверяем локальную историческую панель...';
    results.hidden=true;
    try {
        const payload=await api('/api/fns-research/summary');
        if(payload.status!=='audited') {
            status.textContent=payload.message||'Исторических сведений пока нет.';
            return;
        }
        const a=payload.audit;
        v42Metrics('fns-research-kpis', [
            ['Работодателей',a.unique_employers],
            ['Обучение',a.candidate_train_examples],
            ['Проверка',a.candidate_test_examples]
        ]);
        const graph=$('fns-research-years');graph.replaceChildren();
        const pairs=Object.entries(a.employers_by_year||{});
        const maximum=Math.max(1,...pairs.map(([,n])=>n));
        for(const [year,n] of pairs) {
            const line=document.createElement('div');line.className='bank-demo-model';
            const head=document.createElement('div');head.className='bank-demo-label';
            const name=document.createElement('strong');name.textContent=`${year} год`;
            const count=document.createElement('span');count.textContent=`${n} работодателей`;
            head.append(name,count);
            const track=document.createElement('div');track.className='bank-demo-track';
            const fill=document.createElement('span');fill.style.width=`${Math.round(100*n/maximum)}%`;
            track.append(fill);line.append(head,track);graph.append(line);
        }
        const note=$('fns-research-note');
        note.textContent=a.structural_readiness?
            'Структурная проверка пройдена. Публикации и условия ретроспективного обучения требуют отдельной оценки.':
            (a.blockers||[]).filter(x=>!x.includes('офлайн-аудит')).join(' ');
        const models=$('fns-research-models');models.replaceChildren();
        if(payload.experiment) {
            for(const m of payload.experiment.models||[]) {
                const p=document.createElement('p');
                p.textContent=`${m.model}: Macro F1 ${m.macro_f1}, Balanced Accuracy ${m.balanced_accuracy} (учебно-исследовательская ретроспектива)`;
                models.append(p);
            }
        }
        results.hidden=false;
        status.textContent='Проверка выполнена по локальным файлам. База данных не изменена.';
    } catch(e) { status.textContent=e.message; }
    finally {button.disabled=false;}
}
$('fns-research-refresh').addEventListener('click',showFNSResearchStatus);
