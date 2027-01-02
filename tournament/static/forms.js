// Small helpers for the ordinary pages. Every form also works without this file.
"use strict";

// Ask before deleting.
document.addEventListener("submit", (e) => {
  const question = e.target.dataset.confirm;
  if (question && !confirm(question)) e.preventDefault();
});

document.addEventListener("click", (e) => {
  if (e.target.closest("[data-print]")) print();
});

// Save a match date as soon as it is chosen.
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-autosave]") && e.target.value) e.target.form.requestSubmit();
  if (e.target.matches("[data-shrink]")) shrink(e.target);
});

// On a narrow phone the tabs scroll sideways. Bring the current one into view.
const tabs = document.querySelector(".tabs");
const current = document.querySelector(".tabs [aria-current]");
if (current) tabs.scrollLeft = current.offsetLeft - tabs.clientWidth / 2 + current.offsetWidth / 2;

// Phone photos are several megabytes. Make them small before sending, so the big screen loads them at once.
async function smaller(file) {
  try {
    const picture = await createImageBitmap(file);
    const scale = Math.min(1, 800 / Math.max(picture.width, picture.height));
    if (scale === 1 && file.size < 300000) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
    picture.close();
    const blob = await new Promise((done) => canvas.toBlob(done, "image/webp", 0.85));
    return blob ? new File([blob], file.name, { type: blob.type }) : file; // the name finds the player
  } catch {
    return file; // not a picture this browser can read: let the server decide
  }
}

const shrinking = new Map(); // each file box that is still working, and its job

function shrink(input) {
  const chosen = [...input.files];
  const job = (async () => {
    const files = new DataTransfer();
    for (const file of chosen) files.items.add(await smaller(file));
    if (shrinking.get(input) === job) input.files = files.files; // unless others were chosen meanwhile
  })().catch(() => {}).finally(() => {
    if (shrinking.get(input) === job) shrinking.delete(input);
  });
  shrinking.set(input, job);
}

// Pressing the button early waits until the photos are ready.
document.addEventListener("submit", async (e) => {
  const form = e.target, button = e.submitter;
  const jobs = () => [...shrinking].filter(([input]) => input.form === form).map(([, job]) => job);
  if (e.defaultPrevented || !jobs().length) return;
  e.preventDefault();
  const label = button && button.textContent;
  if (button) { button.disabled = true; button.textContent = "Preparing photos..."; }
  while (jobs().length) await Promise.all(jobs());
  if (button) { button.disabled = false; button.textContent = label; }
  form.requestSubmit(button);
});
