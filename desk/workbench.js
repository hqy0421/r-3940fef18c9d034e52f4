import {
    action, label, link, localDate, node, pill, renderCondition, renderCosts,
    renderHistory, renderMetrics, renderObservations,
} from "./display.js";
import { renderSample } from "./drilldown.js";

const byId = (id) => document.getElementById(id);
const state = {
    selected: null,
    catalog: null,
    listing: null,
    view: null,
    generation: 0,
    timer: null,
    busy: false,
};

async function request(path, record) {
    const response = await fetch(path, record === undefined ? undefined : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(record),
    });
    const content = await response.json();
    if (!response.ok) {
        throw new Error(content.error || "The operation could not be applied.");
    }
    return content;
}

function notify(message, error = false) {
    const notice = byId("notice");
    notice.textContent = message;
    notice.classList.toggle("error", error);
    notice.hidden = !message;
}

async function perform(work) {
    if (state.busy) {
        return;
    }
    state.busy = true;
    notify("");
    try {
        await work();
    } catch (error) {
        notify(error.message, true);
    } finally {
        state.busy = false;
    }
}

function renderChannels(heads) {
    const cards = heads.map(head => {
        const card = node("div", "channel-card");
        const info = node("div");
        info.append(node("strong", null, label(head.channel)));
        info.append(node("p", "subtle", head.build + " · r" + head.revision));
        const actions = node("div", "channel-links");
        const preview = link("Open", "/preview?channel=" + head.channel);
        preview.target = "_blank";
        preview.rel = "noopener";
        actions.append(preview, action("History", () => perform(() => showHistory(head)), "text-button"));
        card.append(info, actions);
        return card;
    });
    byId("channels").replaceChildren(...cards);
}

function renderQueue(items) {
    const queue = byId("experiments");
    if (!items.length) {
        queue.replaceChildren(node("p", "subtle", "No experiments yet."));
        return;
    }
    const buttons = items.map(item => {
        const button = action(item.title, () => select(item.id), "queue-item");
        const meta = node("small", null, item.scenes.join(" + ") + " · " + localDate(item.created));
        button.append(meta, pill(item.outcome));
        if (state.selected === item.id) {
            button.setAttribute("aria-current", "true");
        }
        return button;
    });
    queue.replaceChildren(...buttons);
}

async function showHistory(head) {
    const result = await request("/api/history/" + head.channel);
    byId("history-title").textContent = label(head.channel) + " channel history";
    renderHistory(byId("history-contents"), result.deliveries);
    const footer = byId("history-actions");
    footer.replaceChildren();
    if (head.kind === "promotion") {
        footer.append(action("Restore previous build", () => perform(async () => {
            await request("/api/rollback/" + head.channel, { revision: head.revision });
            byId("history").close();
            await refresh();
            notify(label(head.channel) + " now serves the previous build.");
        })));
    }
    byId("history").showModal();
}

function renderDecision(view) {
    const report = view.assessment;
    const container = byId("decision");
    const body = node("div");
    body.append(pill(report.outcome), node("p", null, report.reason));
    const promotions = node("div", "promotions");
    if (report.outcome === "eligible") {
        for (const head of state.listing.channels) {
            if (head.build !== view.plan.reference) {
                continue;
            }
            promotions.append(action("Promote to " + label(head.channel), () => perform(async () => {
                await request("/api/promote/" + view.plan.id + "/" + head.channel, { revision: head.revision });
                await refresh();
                notify(label(head.channel) + " now serves " + view.plan.candidate + ".");
            }), head.channel === "trial" ? "primary" : ""));
        }
    }
    container.dataset.outcome = report.outcome;
    container.replaceChildren(body, promotions);
}

function ticketLink(id) {
    const element = link("Open collection tab", "/collect?ticket=" + encodeURIComponent(id), "button");
    element.target = "_blank";
    element.rel = "noopener";
    return element;
}

function renderCollector(view) {
    const target = byId("collector");
    const next = view.next;
    if (next.state === "ready") {
        const issue = action(`Issue ${next.scene} ${next.arm} ticket`, () => perform(async () => {
            await request("/api/claim/" + view.plan.id, {});
            await refresh();
        }));
        target.replaceChildren(issue);
    } else if (next.state === "in-flight") {
        const deadline = localDate(new Date(next.expires * 1000));
        const receipt = node("span", "subtle deadline", "Expires " + deadline);
        target.replaceChildren(ticketLink(next.active), receipt);
    } else {
        const message = next.state === "covered" ? "Sample minimum reached" : "Attempt limit reached";
        target.replaceChildren(node("span", "subtle", message));
    }
}

function withdraw(observation) {
    const reason = window.prompt("Why should this recorded observation be withdrawn?");
    if (!reason?.trim()) {
        return;
    }
    return perform(async () => {
        await request("/api/withdraw/" + observation.id, { reason });
        await refresh();
        notify("Observation withdrawn. The decision has been recalculated.");
    });
}

function inspect(observation) {
    return perform(async () => {
        const details = await request("/api/sample/" + observation.id);
        byId("sample-title").textContent = "Round " + details.ticket.round + " sample";
        renderSample(byId("sample-contents"), details);
        byId("sample").showModal();
    });
}

function sceneTitle(key) {
    return state.catalog?.scenes.find(scene => scene.key === key)?.title || key;
}

function renderSceneReports(view) {
    const report = view.assessment;
    const metricBlocks = [];
    const conditionBlocks = [];
    for (const [scene, sceneReport] of Object.entries(report.scenes)) {
        const heading = node("div", "scene-head");
        heading.append(node("h3", null, sceneTitle(scene)), pill(sceneReport.outcome));
        const metrics = node("div");
        renderMetrics(metrics, sceneReport.metrics);
        metricBlocks.push(heading, metrics);
        const condition = node("div");
        renderCondition(condition, sceneReport.samples);
        conditionBlocks.push(condition);
    }
    byId("metrics").replaceChildren(...metricBlocks);
    byId("condition").replaceChildren(...conditionBlocks);
}

function renderReview(view) {
    const plan = view.plan;
    const report = view.assessment;
    byId("scene-name").textContent = plan.scenes.map(sceneTitle).join(" + ");
    byId("experiment-title").textContent = plan.title;
    byId("comparison-path").textContent = plan.reference + " → " + plan.candidate
        + "  ·  " + plan.size.toLocaleString() + " consignments";
    byId("export").href = "/api/archive/" + plan.id;
    const counts = Object.entries(report.scenes).map(([scene, sceneReport]) => {
        const preferred = sceneReport.samples.preferred?.counts || { reference: 0, candidate: 0 };
        return scene + ": " + preferred.reference + " reference / " + preferred.candidate + " candidate";
    });
    byId("cohort-count").textContent = counts.join(" · ");
    renderDecision(view);
    renderSceneReports(view);
    renderObservations(byId("observations"), view, withdraw, inspect);
    renderCollector(view);
    const costScene = byId("cost-scene");
    const chosen = costScene.value;
    costScene.replaceChildren(...plan.scenes.map(scene => option(scene, sceneTitle(scene))));
    if (plan.scenes.includes(chosen)) {
        costScene.value = chosen;
    }
    updateCosts();
}

function updateCosts() {
    const scene = byId("cost-scene").value;
    const arm = byId("cost-arm").value;
    renderCosts(byId("costs"), state.view?.costs?.[scene]?.[arm]);
}

async function refresh() {
    clearTimeout(state.timer);
    const generation = ++state.generation;
    const listing = await request("/api/experiments");
    const chosen = state.selected || listing.experiments[0]?.id;
    const view = chosen ? await request("/api/experiment/" + chosen) : null;
    if (state.generation !== generation) {
        return;
    }
    state.selected = view?.plan.id || null;
    state.listing = listing;
    state.view = view;
    renderChannels(listing.channels);
    renderQueue(listing.experiments);
    byId("empty").hidden = Boolean(view);
    byId("review").hidden = !view;
    if (!view) {
        return;
    }
    renderReview(view);
    if (view.next.state === "in-flight") {
        state.timer = setTimeout(() => {
            refresh().catch(error => notify(error.message, true));
        }, 2200);
    }
}

function select(id) {
    state.selected = id;
    notify("");
    return refresh().catch(error => notify(error.message, true));
}

function option(value, text) {
    const element = node("option", null, text);
    element.value = value;
    return element;
}

function budgetField(metric, name, caption) {
    const wrapper = node("label", null, caption);
    const input = node("input");
    input.type = "number";
    input.name = metric.key + "_" + name;
    input.min = "0";
    input.max = name === "relative" ? "1000" : "100000000";
    input.step = "any";
    input.required = true;
    input.value = metric[name];
    wrapper.append(input);
    return wrapper;
}

function populateForm() {
    const scenes = byId("scenes");
    for (const item of state.catalog.scenes) {
        const wrapper = node("label", "scene-option");
        const box = node("input");
        box.type = "checkbox";
        box.name = "scenes";
        box.value = item.key;
        box.checked = state.catalog.release_scenes.includes(item.key);
        wrapper.append(box, document.createTextNode(item.title));
        scenes.append(wrapper);
    }
    scenes.addEventListener("change", updateSceneDescription);
    for (const arm of ["reference", "candidate"]) {
        const select = byId(arm);
        select.replaceChildren(...state.catalog.builds.map(item => option(item.key, item.title)));
        select.value = arm === "reference" ? "classic" : "indexed";
    }
    for (const metric of state.catalog.metrics) {
        const group = node("fieldset");
        group.append(node("legend", null, metric.title));
        group.append(
            budgetField(metric, "absolute", "Absolute (" + metric.unit + ")"),
            budgetField(metric, "relative", "Relative (%)"),
        );
        byId("budgets").append(group);
    }
    updateSceneDescription();
}

function checkedScenes() {
    return [...byId("scenes").querySelectorAll("input:checked")].map(box => box.value);
}

function updateSceneDescription() {
    const chosen = checkedScenes();
    const text = state.catalog.scenes
        .filter(scene => chosen.includes(scene.key))
        .map(scene => scene.description)
        .join(" ");
    byId("scene-description").textContent = text;
}

async function createExperiment(event) {
    event.preventDefault();
    const errorBox = byId("create-error");
    const submit = event.submitter;
    if (submit.disabled) {
        return;
    }
    errorBox.hidden = true;
    submit.disabled = true;
    try {
        const form = new FormData(event.currentTarget);
        const options = { scenes: checkedScenes() };
        for (const key of ["reference", "candidate"]) {
            options[key] = form.get(key);
        }
        if (form.get("title").trim()) {
            options.title = form.get("title");
        }
        for (const key of ["size", "minimum", "seed", "timeout"]) {
            options[key] = Number(form.get(key));
        }
        options.budget = Object.fromEntries(state.catalog.metrics.map(({ key }) => [key, {
            absolute: Number(form.get(key + "_absolute")),
            relative: Number(form.get(key + "_relative")),
        }]));
        const result = await request("/api/experiments", options);
        byId("create").close();
        await select(result.id);
    } catch (error) {
        errorBox.textContent = error.message;
        errorBox.hidden = false;
    } finally {
        submit.disabled = false;
    }
}

async function start() {
    state.catalog = await request("/api/catalog");
    populateForm();
    for (const key of ["open-create", "empty-create"]) {
        byId(key).addEventListener("click", () => {
            byId("create-error").hidden = true;
            byId("create").showModal();
        });
    }
    byId("close-create").addEventListener("click", () => byId("create").close());
    byId("close-history").addEventListener("click", () => byId("history").close());
    byId("close-sample").addEventListener("click", () => byId("sample").close());
    byId("create-form").addEventListener("submit", createExperiment);
    byId("cost-arm").addEventListener("change", updateCosts);
    byId("cost-scene").addEventListener("change", updateCosts);
    window.addEventListener("focus", () => refresh().catch(error => notify(error.message, true)));
    await refresh();
}

start().catch(error => notify(error.message, true));
