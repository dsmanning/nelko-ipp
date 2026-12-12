"use strict";

const $ = (selector) => document.querySelector(selector);
const all = (selector) => Array.from(document.querySelectorAll(selector));

let mode = "text";
let align = "left";
let rotate = 0;
let imageBase64 = null;
let previewTimer = null;
let inFlight = null;

/* Every request goes through here, so a design pass can rewrite the markup
   without touching how the page talks to the server. */
async function call(path, options) {
  try {
    const response = await fetch(path, options);
    const body = await response.json();
    return { ok: response.ok, body };
  } catch (error) {
    // Covers a dropped connection (fetch rejects -- most likely mid-print,
    // since /api/print holds the request open for the multi-second Bluetooth
    // send) and a response body that was not valid JSON. Either way ok must
    // be false, or a caller keyed on it reads a field that was never sent.
    return { ok: false, body: { error: String(error), hint: "" } };
  }
}

/* Density is not here: the API defaults it, and the CLI's --density is where
   you change it. It was a slider you set once and never touched again, sitting
   between the thing you are making and the picture of what it will look like. */
function spec() {
  const built = { mode };
  if (mode === "text") {
    built.text = $("#text-body").value;
    built.size = Number($("#text-size").value);
    built.align = align;
  } else if (mode === "qr") {
    built.data = $("#qr-data").value;
  } else if (mode === "barcode") {
    built.data = $("#barcode-data").value;
    built.symbology = $("#symbology").value;
  } else if (mode === "image") {
    built.image_b64 = imageBase64;
    built.rotate = rotate;
  }
  return built;
}

function hasContent(built) {
  if (built.mode === "image") return Boolean(built.image_b64);
  return Boolean((built.text || built.data || "").trim());
}

function showPreview(data, error, hint) {
  const image = $("#preview-image");
  const caption = $("#preview-caption");

  if (!data) {
    image.removeAttribute("src");
    caption.textContent = error ? error + (hint ? " — " + hint : "") : "";
    $("#preview").dataset.state = error ? "error" : "empty";
    $("#allow-long").hidden = true;
    return;
  }
  image.src = data.png;
  caption.textContent =
    "48 × " + data.label_mm + " mm · " + data.job_bytes.toLocaleString() + " bytes";
  $("#preview").dataset.state = "ready";
  $("#allow-long").hidden = !data.too_long;
}

/* Debounced and abortable: typing a URL should not queue twenty renders, and a
   slow one must not land after a newer one. */
function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(preview, 300);
}

async function preview() {
  const built = spec();
  if (!hasContent(built)) return showPreview(null);

  if (inFlight) inFlight.abort();
  inFlight = new AbortController();

  try {
    const response = await fetch("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(built),
      signal: inFlight.signal,
    });
    const body = await response.json();
    if (!response.ok) return showPreview(null, body.error, body.hint);
    showPreview(body);
  } catch (error) {
    if (error.name !== "AbortError") showPreview(null, String(error));
  }
}

async function print() {
  const built = spec();
  built.allow_long = $("#allow-long-box").checked;

  $("#result").textContent = "printing…";
  const { ok, body } = await call("/api/print", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(built),
  });
  $("#result").textContent = ok
    ? "printed " + body.job_bytes.toLocaleString() + " bytes via " + body.port
    : body.error + (body.hint ? " — " + body.hint : "");
}

/* Reachability, not discovery. Discovery only proves the OS knows about a
   paired device; this opens the real link, which is the only thing that proves
   the printer is on, in range, and free. */
async function checkPrinter() {
  const button = $("#check");
  const line = $("#status-line");

  /* The connect can take twenty seconds against an absent printer, and a
     second probe would only collect the 409 the print lock answers with. */
  button.disabled = true;
  line.textContent = "checking…";
  $("#status").dataset.state = "checking";
  try {
    const { ok, body } = await call("/api/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    line.textContent = ok
      ? "reachable on " + body.port
      : body.error + (body.hint ? " — " + body.hint : "");
    $("#status").dataset.state = ok ? "ready" : "error";
  } finally {
    button.disabled = false;
  }
}

/* One exclusive choice spread over several buttons. The picked value lives in
   a variable rather than being read back out of aria-pressed, so the markup
   never becomes the source of truth for something the server validates. */
function segmented(selector, pick) {
  const buttons = all(selector);
  for (const button of buttons) {
    button.addEventListener("click", () => {
      for (const other of buttons) {
        other.setAttribute("aria-pressed", String(other === button));
      }
      pick(button.dataset);
      schedulePreview();
    });
  }
}

segmented("#align button", (data) => { align = data.align; });
segmented("#rotate button", (data) => { rotate = Number(data.rotate); });

for (const tab of all("#modes button")) {
  tab.addEventListener("click", () => {
    mode = tab.dataset.mode;
    for (const other of all("#modes button")) {
      other.setAttribute("aria-selected", String(other === tab));
    }
    for (const fields of all("[data-fields]")) {
      fields.hidden = fields.dataset.fields !== mode;
    }
    schedulePreview();
  });
}

$("#image-file").addEventListener("change", (event) => {
  const file = event.target.files[0];
  if (!file) {
    imageBase64 = null;
    return schedulePreview();
  }
  const reader = new FileReader();
  reader.onload = () => {
    imageBase64 = String(reader.result).split(",")[1];
    schedulePreview();
  };
  reader.readAsDataURL(file);
});

$("#label").addEventListener("input", schedulePreview);

$("#label").addEventListener("submit", (event) => {
  event.preventDefault();
  print();
});

$("#check").addEventListener("click", checkPrinter);
