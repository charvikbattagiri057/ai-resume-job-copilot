const BRIDGE_URL = "http://127.0.0.1:8765";

const bridgeBadge = document.getElementById("bridgeBadge");
const pageTitleEl = document.getElementById("pageTitle");
const pageUrlEl = document.getElementById("pageUrl");
const tailorBtn = document.getElementById("tailorBtn");
const autofillBtn = document.getElementById("autofillBtn");
const appliedBtn = document.getElementById("appliedBtn");
const skipBtn = document.getElementById("skipBtn");
const resultCard = document.getElementById("resultCard");
const statusMsg = document.getElementById("statusMsg");

let currentTab = null;
let currentTailorResult = null;

function setStatus(msg) {
  statusMsg.textContent = msg;
}

async function checkBridge() {
  try {
    const resp = await fetch(`${BRIDGE_URL}/health`);
    if (!resp.ok) throw new Error("Bridge error");
    const data = await resp.json();
    bridgeBadge.textContent = `Connected (${data.name.split(" ")[0] || "OK"})`;
    bridgeBadge.className = "badge ok";
    return true;
  } catch {
    bridgeBadge.textContent = "Bridge Offline";
    bridgeBadge.className = "badge err";
    setStatus("Run: python main.py serve");
    return false;
  }
}

function showResult(res) {
  currentTailorResult = res;
  resultCard.style.display = "block";
  document.getElementById("resCompany").textContent = res.company || "-";
  document.getElementById("resRole").textContent = res.role || "-";
  document.getElementById("resFit").textContent = res.fit_score ?? "-";
  document.getElementById("resPdf").textContent = res.pdf_path || "-";
  autofillBtn.disabled = false;
  appliedBtn.disabled = false;
  skipBtn.disabled = false;
}

async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  currentTab = tab;
  pageTitleEl.textContent = tab.title || "Current Page";
  pageUrlEl.textContent = tab.url || "";

  const stored = await chrome.storage.local.get([tab.url]);
  if (stored[tab.url]) {
    showResult(stored[tab.url]);
  }
  await checkBridge();
}

tailorBtn.addEventListener("click", async () => {
  if (!currentTab) return;
  tailorBtn.disabled = true;
  setStatus("Extracting JD & tailoring 1-page Typst PDF...");
  try {
    const [{ result: pageText }] = await chrome.scripting.executeScript({
      target: { tabId: currentTab.id },
      func: () => (document.body ? document.body.innerText.slice(0, 12000) : ""),
    });

    const resp = await fetch(`${BRIDGE_URL}/tailor`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: currentTab.url, jd_text: pageText }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Tailor failed");

    showResult(data);
    await chrome.storage.local.set({ [currentTab.url]: data });
    setStatus("PDF compiled & saved! Click Autofill (HITL) next.");
  } catch (err) {
    setStatus(`Error: ${err.message}`);
  } finally {
    tailorBtn.disabled = false;
  }
});

autofillBtn.addEventListener("click", async () => {
  if (!currentTab) return;
  autofillBtn.disabled = true;
  setStatus("Fetching profile & generating screening answers...");
  try {
    const profileResp = await fetch(`${BRIDGE_URL}/profile`);
    const profile = await profileResp.json();

    const [{ result: questions }] = await chrome.scripting.executeScript({
      target: { tabId: currentTab.id },
      func: () => {
        const tas = Array.from(document.querySelectorAll("textarea"));
        return tas
          .filter((el) => el.offsetParent !== null)
          .slice(0, 5)
          .map(
            (el, i) =>
              el.getAttribute("aria-label") ||
              el.getAttribute("placeholder") ||
              el.getAttribute("name") ||
              `Application Question ${i + 1}`
          );
      },
    });

    let answers = [];
    if (questions && questions.length > 0) {
      const ansResp = await fetch(`${BRIDGE_URL}/answer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ questions }),
      });
      const ansData = await ansResp.json();
      answers = ansData.answers || [];
    }

    await chrome.scripting.executeScript({
      target: { tabId: currentTab.id },
      args: [profile, answers],
      func: (prof, qaList) => {
        const contact = prof.contact || {};
        const fullName = prof.name || "";
        const parts = fullName.split(" ");
        const firstName = parts[0] || "";
        const lastName = parts.slice(1).join(" ");

        const fillMatch = (patterns, val) => {
          if (!val) return;
          for (const pat of patterns) {
            const inputs = document.querySelectorAll(
              `input[name*="${pat}" i], input[id*="${pat}" i], input[placeholder*="${pat}" i], input[aria-label*="${pat}" i]`
            );
            for (const inp of inputs) {
              if (inp.offsetParent !== null && !inp.value) {
                inp.focus();
                inp.value = val;
                inp.dispatchEvent(new Event("input", { bubbles: true }));
                inp.dispatchEvent(new Event("change", { bubbles: true }));
                return;
              }
            }
          }
        };

        fillMatch(["first_name", "first name", "fname"], firstName);
        fillMatch(["last_name", "last name", "lname"], lastName);
        fillMatch(["full_name", "full name", "name"], fullName);
        fillMatch(["email"], contact.email || "");
        fillMatch(["phone", "mobile", "tel"], contact.phone || "");
        fillMatch(["github", "portfolio", "website"], contact.github || "");
        fillMatch(["location", "city"], prof.location || "");

        const tas = Array.from(document.querySelectorAll("textarea")).filter(
          (el) => el.offsetParent !== null
        );
        qaList.forEach((qa, idx) => {
          if (tas[idx] && !tas[idx].value) {
            tas[idx].focus();
            tas[idx].value = qa.answer;
            tas[idx].dispatchEvent(new Event("input", { bubbles: true }));
            tas[idx].dispatchEvent(new Event("change", { bubbles: true }));
          }
        });

        const btns = Array.from(document.querySelectorAll('button, input[type="submit"]'));
        for (const el of btns) {
          const txt = (el.innerText || el.value || "").toLowerCase();
          if (/submit|apply|send application|finish/.test(txt)) {
            el.style.outline = "4px solid #ef4444";
            el.style.boxShadow = "0 0 12px rgba(239, 68, 68, 0.85)";
            el.scrollIntoView({ behavior: "smooth", block: "center" });
          }
        }
      },
    });

    setStatus("Form autofilled & Submit highlighted! Attach PDF, submit, then click Mark Applied.");
  } catch (err) {
    setStatus(`Error: ${err.message}`);
  } finally {
    autofillBtn.disabled = false;
  }
});

async function markStatus(status) {
  if (!currentTab) return;
  try {
    const resp = await fetch(`${BRIDGE_URL}/mark`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: currentTab.url,
        status,
        pdf_path: currentTailorResult ? currentTailorResult.pdf_path : "",
      }),
    });
    if (!resp.ok) throw new Error("Update failed");
    setStatus(`Logged in tracker.db as ${status}.`);
  } catch (err) {
    setStatus(`Error: ${err.message}`);
  }
}

appliedBtn.addEventListener("click", () => markStatus("APPLIED"));
skipBtn.addEventListener("click", () => markStatus("SKIPPED"));

init();
