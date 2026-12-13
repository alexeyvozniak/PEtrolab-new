// All writes are confined to fixture creation before the installed UI opens.
import assert from "node:assert/strict";
export async function checkInstalledRocks({fixture, withWindow, serviceRequest, until, click}) {
  const { projectPath, samples, analyses } = fixture;
  const snapshot = () => samples.map(sample_id => serviceRequest("project.rocks.sample", {
    project_database_path: projectPath, sample_id,
  }));
  const before = snapshot();
  const labels = ["K-17", "K-17b"], selected = [analyses.A1, analyses.T1];
  await withWindow(async (evaluate, screenshot) => {
    await click(evaluate, "Породы");
    await until("installed rock chemistry sections", () => evaluate(() => {
      const names = [...document.querySelectorAll("button")].map(b => b.textContent.trim());
      return ["Оксиды", "Элементы и РЗЭ", "Изотопия"].every(s => names.includes(s));
    }));
    for (const [i, side] of ["A","B"].entries()) {
      await click(evaluate, "Изменить выборку " + side);
      await until("exact synthetic Sample " + side, () => evaluate((sampleId, label) => {
        const match = [...document.querySelectorAll('dialog[open] .rk-choice-list button')]
          .filter(b => b.querySelector("strong")?.textContent === label && b.querySelector("small")?.textContent.endsWith(" · " + sampleId));
        if (match.length !== 1) return false;
        match[0].click(); return true;
      }, samples[i], labels[i]));
      await until("explicit whole-rock assay " + side, () => evaluate((id, forbidden) => {
        const rows = [...document.querySelectorAll('dialog[open] label.rk-assay')];
        const find = id => rows.find(r => [...r.querySelectorAll("small")].some(s => s.textContent === "ID: " + id));
        if (!forbidden.every(id => find(id)?.querySelector("input")?.disabled === true)) return false;
        const row = find(id), box = row?.querySelector("input");
        if (!box || box.disabled || ![...row.querySelectorAll("small")].some(s => s.textContent === "Валовая проба")) return false;
        if (!box.checked) box.click();
        return true;
      }, selected[i], i ? [] : [analyses.U1, analyses.E1]));
      await click(evaluate, "Применить · 1");
    }
    await until("A/B matrix shows exact IDs and measured zero", () => evaluate((ids, names) => {
      const cells = [...document.querySelectorAll(".rk-table thead th")].slice(1);
      const mg = [...document.querySelectorAll(".rk-table tbody tr")].find(r => r.querySelector("th")?.textContent.startsWith("MgO "));
      return cells.length === 2 && cells.every((c,i) => c.querySelector("small")?.title === ids[i]
        && c.querySelector("button")?.textContent === names[i]) && mg?.querySelector("td button")?.textContent === "0";
    }, selected, labels));
    await screenshot("AT-rocks-native-A-B");
  }, { projectPath });
  assert.deepEqual(snapshot(), before, "Read-only chemistry changed a synthetic Sample or its linked analyses");
  return { samples, selected, excluded: [analyses.U1, analyses.E1], measuredMgO: 0, unchangedSampleRecords: true };
}
