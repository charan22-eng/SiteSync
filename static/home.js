"use strict";

const menu = document.getElementById("site-menu-toggle");
const navigation = document.getElementById("site-nav");
menu.hidden = false;
menu.addEventListener("click", () => {
  menu.setAttribute("aria-expanded", String(menu.getAttribute("aria-expanded") !== "true"));
});
navigation.addEventListener("click", event => {
  if (event.target.closest("a")) menu.setAttribute("aria-expanded", "false");
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && menu.getAttribute("aria-expanded") === "true") {
    menu.setAttribute("aria-expanded", "false");
    menu.focus();
  }
});

const tabList = document.querySelector(".workflow-tabs");
const tabs = [...tabList.querySelectorAll('[role="tab"]')];

function selectStage(active, focus = false) {
  for (const tab of tabs) {
    const selected = tab === active;
    const panel = document.getElementById(tab.getAttribute("aria-controls"));
    const entering = selected && panel.hidden;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    panel.hidden = !selected;
    panel.classList.toggle("entering", entering);
  }
  if (focus) active.focus();
}

tabList.addEventListener("click", event => {
  const tab = event.target.closest('[role="tab"]');
  if (tab) selectStage(tab);
});
tabList.addEventListener("keydown", event => {
  const current = tabs.indexOf(event.target);
  if (current < 0) return;
  const next = {
    ArrowDown: (current + 1) % tabs.length,
    ArrowUp: (current + tabs.length - 1) % tabs.length,
    Home: 0,
    End: tabs.length - 1,
  }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  selectStage(tabs[next], true);
});

function selectStageFromHash() {
  const tab = tabs.find(item => "#" + item.id === window.location.hash);
  if (tab) selectStage(tab);
}
window.addEventListener("hashchange", selectStageFromHash);
document.querySelector(".workrail").addEventListener("click", event => {
  const link = event.target.closest("a");
  const stage = link && tabs.find(tab => "#" + tab.id === link.hash);
  if (stage) selectStage(stage);
});
selectStageFromHash();

// Reveal each section once while keeping its content readable before JavaScript runs.
if ("IntersectionObserver" in window) {
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      entry.target.classList.add("arriving");
      observer.unobserve(entry.target);
    }
  }, {threshold: 0.08});
  document.querySelectorAll(".section-intro, .workflow-grid, .platform-visual, .platform-copy, .pilot-copy, .pilot-results, .get-started")
    .forEach(section => observer.observe(section));
}
