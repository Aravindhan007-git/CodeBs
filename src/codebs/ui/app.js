(function () {
  "use strict";

  const state = {
    repoId: null,
    files: [],
  };

  const statusDot = document.getElementById("status-dot");
  const statusText = document.getElementById("status-text");

  const tabs = [
    { tab: document.getElementById("tab-zip"), panel: document.getElementById("panel-zip") },
    { tab: document.getElementById("tab-github"), panel: document.getElementById("panel-github") },
  ];

  const zipForm = document.getElementById("zip-form");
  const zipFileInput = document.getElementById("zip-file");
  const zipSubmit = document.getElementById("zip-submit");

  const githubForm = document.getElementById("github-form");
  const githubUrlInput = document.getElementById("github-url");
  const githubRefInput = document.getElementById("github-ref");
  const githubSubmit = document.getElementById("github-submit");

  const loadFeedback = document.getElementById("load-feedback");
  const workspace = document.getElementById("workspace");
  const repoMeta = document.getElementById("repo-meta");
  const repoIdBadge = document.getElementById("repo-id-badge");
  const repoStats = document.getElementById("repo-stats");
  const repoLanguages = document.getElementById("repo-languages");
  const filesCount = document.getElementById("files-count");
  const fileFilterInput = document.getElementById("file-filter-input");
  const fileList = document.getElementById("file-list");

  const searchForm = document.getElementById("search-form");
  const searchQueryInput = document.getElementById("search-query");
  const searchSubmit = document.getElementById("search-submit");
  const searchFeedback = document.getElementById("search-feedback");
  const searchResults = document.getElementById("search-results");

  const askForm = document.getElementById("ask-form");
  const askQuestionInput = document.getElementById("ask-question");
  const askSubmit = document.getElementById("ask-submit");
  const askFeedback = document.getElementById("ask-feedback");
  const askResult = document.getElementById("ask-result");
  const askAnswer = document.getElementById("ask-answer");
  const askCitations = document.getElementById("ask-citations");

  function setFeedback(el, message, kind) {
    if (!message) {
      el.hidden = true;
      el.textContent = "";
      el.className = "feedback";
      return;
    }
    el.hidden = false;
    el.textContent = message;
    el.className = "feedback" + (kind ? " " + kind : "");
  }

  function selectTab(index) {
    tabs.forEach((entry, i) => {
      const active = i === index;
      entry.tab.setAttribute("aria-selected", active ? "true" : "false");
      entry.tab.tabIndex = active ? 0 : -1;
      entry.panel.hidden = !active;
    });
  }

  tabs.forEach((entry, index) => {
    entry.tab.addEventListener("click", () => selectTab(index));
    entry.tab.addEventListener("keydown", (event) => {
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        const nextIndex = (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        selectTab(nextIndex);
        tabs[nextIndex].tab.focus();
      }
    });
  });

  async function readErrorDetail(response) {
    try {
      const data = await response.json();
      if (data && typeof data.detail === "string") {
        return data.detail;
      }
    } catch {
      // Ignore JSON parse errors on non-JSON error responses.
    }
    return "Request failed (HTTP " + response.status + ").";
  }

  function renderFiles(filterText) {
    const query = filterText.trim().toLowerCase();
    const matched = query
      ? state.files.filter((file) => file.path.toLowerCase().includes(query))
      : state.files;

    fileList.replaceChildren();
    if (matched.length === 0) {
      const empty = document.createElement("li");
      empty.textContent = "No matching files.";
      fileList.appendChild(empty);
      return;
    }

    const fragment = document.createDocumentFragment();
    matched.slice(0, 300).forEach((file) => {
      const li = document.createElement("li");
      const pathSpan = document.createElement("span");
      pathSpan.textContent = file.path;
      const metaSpan = document.createElement("span");
      metaSpan.className = "muted";
      metaSpan.textContent = file.language + " · " + file.size_bytes + " B";
      li.append(pathSpan, metaSpan);
      fragment.appendChild(li);
    });
    fileList.appendChild(fragment);
  }

  function renderRepo(data) {
    state.repoId = data.repo_id;
    state.files = Array.isArray(data.files) ? data.files : [];

    workspace.hidden = false;
    repoMeta.textContent = data.source_name + (data.unwrapped_root ? " (unwrapped " + data.unwrapped_root + ")" : "");
    repoIdBadge.textContent = "ID: " + data.repo_id.slice(0, 12);

    const stats = [
      { label: "Included files", value: data.included_count },
      { label: "Skipped", value: data.skipped_count },
      { label: "Code chunks", value: data.chunk_count },
      { label: "Total size", value: Math.max(1, Math.round(data.total_bytes / 1024)) + " KiB" },
    ];
    repoStats.replaceChildren();
    stats.forEach((item) => {
      const box = document.createElement("div");
      box.className = "stat-box";
      const val = document.createElement("div");
      val.className = "stat-value";
      val.textContent = String(item.value);
      const lbl = document.createElement("div");
      lbl.className = "stat-label";
      lbl.textContent = item.label;
      box.append(val, lbl);
      repoStats.appendChild(box);
    });

    repoLanguages.replaceChildren();
    Object.entries(data.languages || {}).forEach(([lang, count]) => {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = lang + ": " + count;
      repoLanguages.appendChild(chip);
    });

    filesCount.textContent = String(state.files.length);
    fileFilterInput.value = "";
    renderFiles("");

    searchResults.replaceChildren();
    setFeedback(searchFeedback, "", "");
    askResult.hidden = true;
    setFeedback(askFeedback, "", "");
  }

  fileFilterInput.addEventListener("input", () => {
    renderFiles(fileFilterInput.value);
  });

  zipForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = zipFileInput.files && zipFileInput.files[0];
    if (!file) {
      setFeedback(loadFeedback, "Please choose a .zip file first.", "error");
      zipFileInput.focus();
      return;
    }

    zipSubmit.disabled = true;
    setFeedback(loadFeedback, "Uploading and indexing repository…", "");

    try {
      const formData = new FormData();
      formData.append("file", file);
      const response = await fetch("/repos/upload", { method: "POST", body: formData });
      if (!response.ok) {
        setFeedback(loadFeedback, await readErrorDetail(response), "error");
        return;
      }
      const data = await response.json();
      renderRepo(data);
      setFeedback(loadFeedback, "Repository indexed and ready for search & Q&A.", "ok");
    } catch {
      setFeedback(loadFeedback, "Network error while uploading repository.", "error");
    } finally {
      zipSubmit.disabled = false;
    }
  });

  githubForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = githubUrlInput.value.trim();
    if (!url) {
      setFeedback(loadFeedback, "Please enter a public https://github.com/owner/repo URL.", "error");
      githubUrlInput.focus();
      return;
    }

    githubSubmit.disabled = true;
    setFeedback(loadFeedback, "Fetching and indexing GitHub repository…", "");

    try {
      const payload = { url };
      const ref = githubRefInput.value.trim();
      if (ref) {
        payload.ref = ref;
      }
      const response = await fetch("/repos/github", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        setFeedback(loadFeedback, await readErrorDetail(response), "error");
        return;
      }
      const data = await response.json();
      renderRepo(data);
      setFeedback(loadFeedback, "GitHub repository indexed and ready for search & Q&A.", "ok");
    } catch {
      setFeedback(loadFeedback, "Network error while importing repository.", "error");
    } finally {
      githubSubmit.disabled = false;
    }
  });

  searchForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.repoId) {
      setFeedback(searchFeedback, "Load a repository first.", "error");
      return;
    }
    const query = searchQueryInput.value.trim();
    if (!query) {
      setFeedback(searchFeedback, "Enter a search query.", "error");
      searchQueryInput.focus();
      return;
    }

    searchSubmit.disabled = true;
    setFeedback(searchFeedback, "Searching code…", "");
    searchResults.replaceChildren();

    try {
      const response = await fetch("/repos/" + encodeURIComponent(state.repoId) + "/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, top_k: 5 }),
      });
      if (!response.ok) {
        setFeedback(searchFeedback, await readErrorDetail(response), "error");
        return;
      }
      const data = await response.json();
      if (!data.results || data.results.length === 0) {
        setFeedback(searchFeedback, "No matching code snippets found.", "");
        return;
      }

      setFeedback(searchFeedback, "Found " + data.results.length + " matching snippet(s).", "ok");
      const fragment = document.createDocumentFragment();
      data.results.forEach((item) => {
        const card = document.createElement("article");
        card.className = "snippet-card";

        const head = document.createElement("div");
        head.className = "snippet-head";
        const loc = document.createElement("span");
        loc.textContent = item.path + ":" + item.start_line + "-" + item.end_line;
        const score = document.createElement("span");
        score.className = "muted";
        score.textContent = "score " + item.score;
        head.append(loc, score);

        const pre = document.createElement("pre");
        const code = document.createElement("code");
        code.textContent = item.content;
        pre.appendChild(code);

        card.append(head, pre);
        fragment.appendChild(card);
      });
      searchResults.appendChild(fragment);
    } catch {
      setFeedback(searchFeedback, "Network error while searching.", "error");
    } finally {
      searchSubmit.disabled = false;
    }
  });

  askForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.repoId) {
      setFeedback(askFeedback, "Load a repository first.", "error");
      return;
    }
    const question = askQuestionInput.value.trim();
    if (!question) {
      setFeedback(askFeedback, "Enter a question.", "error");
      askQuestionInput.focus();
      return;
    }

    askSubmit.disabled = true;
    askResult.hidden = true;
    setFeedback(askFeedback, "Generating grounded answer…", "");

    try {
      const response = await fetch("/repos/" + encodeURIComponent(state.repoId) + "/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, top_k: 5 }),
      });
      if (!response.ok) {
        setFeedback(askFeedback, await readErrorDetail(response), "error");
        return;
      }
      const data = await response.json();
      setFeedback(askFeedback, "", "");
      askAnswer.textContent = data.answer;
      askCitations.replaceChildren();
      (data.citations || []).forEach((cit) => {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = cit.path + ":" + cit.start_line + "-" + cit.end_line;
        askCitations.appendChild(chip);
      });
      askResult.hidden = false;
    } catch {
      setFeedback(askFeedback, "Network error while asking question.", "error");
    } finally {
      askSubmit.disabled = false;
    }
  });

  askQuestionInput.addEventListener("keydown", (event) => {
    if (event.isComposing) {
      return;
    }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      askForm.requestSubmit();
    }
  });

  fetch("/health")
    .then((response) => {
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      return response.json();
    })
    .then((data) => {
      statusDot.className = "status-dot ok";
      statusText.textContent = "Online · v" + data.app_version + " · " + data.environment;
    })
    .catch(() => {
      statusDot.className = "status-dot bad";
      statusText.textContent = "Status unavailable";
    });
})();
