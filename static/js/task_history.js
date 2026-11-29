/* Task History */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);

  async function load() {
    try {
      const data = await VL.api("/api/tasks?limit=100");
      const tasks = data.tasks || [];
      $("thCount").textContent = String(tasks.length);
      const host = $("thTasks");
      if (!tasks.length) {
        host.innerHTML = '<div class="empty-mini">Chưa có tác vụ nào. Hãy dùng một công cụ xử lý video để bắt đầu.</div>';
        return;
      }
      host.innerHTML = tasks.map((task) => VL.taskCard(task, { titleLength: 80 })).join("");
    } catch (error) {
      $("thTasks").innerHTML = `<div class="notice danger">${VL.icon("alert")}<span>${VL.escapeHtml(error.message)}</span></div>`;
    }
  }

  $("thRefresh").addEventListener("click", load);
  load();
  window.setInterval(load, 5000);
})();
