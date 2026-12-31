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
  if (e.target.matches("[data-position]")) showStats(e.target);
});

// On a narrow phone the tabs scroll sideways. Bring the current one into view.
const tabs = document.querySelector(".tabs");
const current = document.querySelector(".tabs [aria-current]");
if (current) tabs.scrollLeft = current.offsetLeft - tabs.clientWidth / 2 + current.offsetWidth / 2;

// Goalkeepers have clean sheets and saves; everyone else has goals and assists.
function showStats(select) {
  const keeper = select.value === "Goalkeeper";
  select.form.querySelectorAll("[data-for]").forEach((label) => {
    label.hidden = (label.dataset.for === "keeper") !== keeper;
  });
}
document.querySelectorAll("[data-position]").forEach(showStats);

// Phone photos are several megabytes. Make them small before sending, so the big screen loads them at once.
async function shrink(input) {
  const file = input.files[0];
  if (!file) return;
  try {
    const picture = await createImageBitmap(file);
    const scale = Math.min(1, 800 / Math.max(picture.width, picture.height));
    if (scale === 1 && file.size < 300000) return;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((done) => canvas.toBlob(done, "image/webp", 0.85));
    if (!blob || input.files[0] !== file) return;
    const files = new DataTransfer();
    files.items.add(new File([blob], "picture", { type: blob.type }));
    input.files = files.files;
  } catch {
    // Not a picture this browser can read: send it as it is and let the server decide.
  }
}
