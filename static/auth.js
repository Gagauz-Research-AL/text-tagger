const page = document.body.dataset.page;

function showError(id, message) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = message || "";
  if (message) el.classList.remove("ok");
}

function formObject(form) {
  return Object.fromEntries(new FormData(form).entries());
}

async function postJson(path, payload) {
  const res = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  let body = {};
  try { body = await res.json(); } catch (_) {}
  if (!res.ok) {
    throw new Error(body.error || "Request failed");
  }
  return body;
}

function setBusy(form, busy) {
  const button = form.querySelector("button[type=submit]");
  if (button) button.disabled = busy;
}

function initNotice() {
  const el = document.getElementById("notice");
  if (!el) return;
  const params = new URLSearchParams(window.location.search);
  if (params.has("expired")) {
    el.textContent = "Your session expired. Sign in again to continue.";
    el.dataset.tone = "warning";
    el.hidden = false;
  } else if (params.has("pending")) {
    el.textContent = "Your account is waiting for access. Ask an administrator to verify it.";
    el.dataset.tone = "warning";
    el.hidden = false;
  } else if (params.has("registered")) {
    el.textContent = "Account created. Sign in with your new password.";
    el.dataset.tone = "success";
    el.hidden = false;
  }
}

function enhancePasswordFields() {
  const eye = '<svg class="eye" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6S2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.6"/></svg>';
  const eyeOff = '<svg class="eye-off" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18"/><path d="M10.6 6.2A10.8 10.8 0 0 1 12 6c6 0 9.5 6 9.5 6a17 17 0 0 1-2.3 2.9"/><path d="M6.2 6.7A17.2 17.2 0 0 0 2.5 12s3.5 6 9.5 6a10 10 0 0 0 4.2-.9"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';
  document.querySelectorAll('input[type="password"]').forEach((input) => {
    const wrap = document.createElement("span");
    wrap.className = "password-field";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "password-toggle";
    button.setAttribute("aria-label", "Show password");
    button.setAttribute("aria-pressed", "false");
    button.title = "Show password";
    button.innerHTML = eye + eyeOff;
    wrap.appendChild(button);
    button.addEventListener("click", () => {
      const visible = input.type === "text";
      input.type = visible ? "password" : "text";
      button.setAttribute("aria-pressed", String(!visible));
      button.setAttribute("aria-label", visible ? "Show password" : "Hide password");
      button.title = visible ? "Show password" : "Hide password";
      input.focus();
    });
  });
}

enhancePasswordFields();

if (page === "login") {
  initNotice();
  const loginForm = document.getElementById("login-form");

  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("login-error", "");
    setBusy(loginForm, true);
    try {
      await postJson("/api/auth/login", formObject(loginForm));
      window.location.assign("/");
    } catch (error) {
      showError("login-error", error.message);
    } finally {
      setBusy(loginForm, false);
    }
  });

}

if (page === "register") {
  const form = document.getElementById("register-form");
  const unavailable = document.getElementById("register-unavailable");
  const invite = new URLSearchParams(window.location.search).get("invite") || "";
  if (invite) {
    document.getElementById("reg-invite").value = invite;
    form.hidden = false;
  } else if (unavailable) {
    unavailable.hidden = false;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("register-error", "");
    const values = formObject(form);
    if (values.password !== values.password_confirm) {
      showError("register-error", "Passwords do not match.");
      return;
    }
    if (values.recovery_passphrase !== values.recovery_passphrase_confirm) {
      showError("register-error", "Recovery passphrases do not match.");
      return;
    }
    setBusy(form, true);
    try {
      await postJson("/api/auth/register", {
        invite_code: values.invite_code,
        username: values.username,
        password: values.password,
        recovery_passphrase: values.recovery_passphrase,
      });
      window.location.assign("/login?registered=1");
    } catch (error) {
      showError("register-error", error.message);
      setBusy(form, false);
    }
  });
}

if (page === "reset") {
  const resetForm = document.getElementById("reset-form");
  resetForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("reset-error", "");
    const values = formObject(resetForm);
    if (values.new_password !== values.new_password_confirm) {
      showError("reset-error", "New passwords do not match.");
      return;
    }
    if (values.new_recovery_passphrase !== values.new_recovery_passphrase_confirm) {
      showError("reset-error", "New recovery passphrases do not match.");
      return;
    }
    setBusy(resetForm, true);
    try {
      await postJson("/api/auth/reset-password", values);
      resetForm.reset();
      const el = document.getElementById("reset-error");
      el.textContent = "Password reset. You can sign in with the new password.";
      el.classList.add("ok");
    } catch (error) {
      showError("reset-error", error.message);
    } finally {
      setBusy(resetForm, false);
    }
  });
}
