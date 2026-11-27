/* ==========================================================================
   LexFlow Legal — Frontend Application Logic (Vanilla JS + Fetch API)
   ========================================================================== */

let reviewersCache = [];
let currentDetailDocId = null;

// ==========================================================================
// Initialization & Navigation
// ==========================================================================

document.addEventListener("DOMContentLoaded", async () => {
    setupMobileSidebar();
    setupGlobalModals();
    await loadReviewersCache();

    const page = document.body.dataset.page;
    if (page === "dashboard") {
        await loadDashboard();
    } else if (page === "documents") {
        setupDocumentsFilters();
        await loadDocuments();
    } else if (page === "review") {
        setupWorkflowSearch();
        await loadWorkflowBoard();
    } else if (page === "reviewers") {
        setupReviewerForm();
        await loadReviewersPage();
    } else if (page === "comments") {
        await setupCommentsPage();
    } else if (page === "history") {
        setupHistoryFilters();
        await loadHistoryPage();
    }
});

function setupMobileSidebar() {
    const sidebar = document.getElementById("sidebar");
    const overlay = document.getElementById("sidebarOverlay");
    const openBtn = document.getElementById("openSidebarBtn");
    const closeBtn = document.getElementById("closeSidebarBtn");

    const toggle = (show) => {
        if (!sidebar || !overlay) return;
        sidebar.classList.toggle("open", show);
        overlay.classList.toggle("active", show);
    };

    if (openBtn) openBtn.addEventListener("click", () => toggle(true));
    if (closeBtn) closeBtn.addEventListener("click", () => toggle(false));
    if (overlay) overlay.addEventListener("click", () => toggle(false));
}

// ==========================================================================
// Utility Helpers
// ==========================================================================

function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

function showToast(message, isError = false) {
    const container = document.getElementById("toastContainer");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast ${isError ? "toast-error" : ""}`;
    toast.textContent = message;
    container.appendChild(toast);

    setTimeout(() => {
        toast.remove();
    }, 3400);
}

async function apiFetch(url, options = {}) {
    const config = {
        headers: { "Content-Type": "application/json" },
        ...options,
    };
    const response = await fetch(url, config);
    if (response.status === 401) {
        window.location.href = "/login";
        throw new Error("Session expired. Redirecting to login...");
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.error || "An unexpected error occurred.");
    }
    return data;
}

function dueDateBadge(doc) {
    if (!doc.due_date) return `<span class="muted-hint">No due date</span>`;
    const overdueTag = doc.is_overdue ? `<span class="badge badge-overdue">Overdue</span>` : "";
    return `<span style="white-space: nowrap; font-size: 0.82rem;">${escapeHtml(doc.due_date)}</span>${overdueTag}`;
}

function statusBadge(status) {
    const slug = status.toLowerCase().replace(/\s+/g, "-");
    return `<span class="badge badge-status-${escapeHtml(slug)}">${escapeHtml(status)}</span>`;
}

function priorityBadge(priority) {
    const slug = priority.toLowerCase();
    return `<span class="badge badge-priority-${escapeHtml(slug)}">${escapeHtml(priority)}</span>`;
}

function openModal(id) {
    const el = document.getElementById(id);
    if (el) {
        el.classList.add("open");
        el.setAttribute("aria-hidden", "false");
    }
}

function closeModal(id) {
    const el = document.getElementById(id);
    if (el) {
        el.classList.remove("open");
        el.setAttribute("aria-hidden", "true");
    }
}

// ==========================================================================
// Reviewers Cache & Dropdown Population
// ==========================================================================

async function loadReviewersCache() {
    try {
        const data = await apiFetch("/api/reviewers");
        reviewersCache = data.reviewers || [];
        populateReviewerSelect("docReviewer", "Unassigned");
        populateReviewerSelect("detailReviewerSelect", "Unassigned");
        populateReviewerSelect("detailCommentAuthor", "Post as Legal Admin");
        populateReviewerSelect("commentReviewerSelect", "Legal Admin");
    } catch (err) {
        console.error("Failed to load reviewers:", err);
    }
}

function populateReviewerSelect(selectId, defaultLabel) {
    const select = document.getElementById(selectId);
    if (!select) return;
    const currentValue = select.value;
    select.innerHTML = `<option value="">${escapeHtml(defaultLabel)}</option>`;
    reviewersCache.forEach((rev) => {
        const opt = document.createElement("option");
        opt.value = rev.id;
        opt.textContent = `${rev.name} (${rev.role})`;
        select.appendChild(opt);
    });
    if (currentValue) select.value = currentValue;
}

// ==========================================================================
// Global Document Create / Edit & Detail Modals
// ==========================================================================

function setupGlobalModals() {
    const docForm = document.getElementById("documentForm");
    if (docForm) {
        docForm.addEventListener("submit", handleDocumentFormSubmit);
    }

    const detailStatus = document.getElementById("detailStatusSelect");
    if (detailStatus) {
        detailStatus.addEventListener("change", async (e) => {
            if (!currentDetailDocId) return;
            try {
                await apiFetch(`/api/documents/${currentDetailDocId}`, {
                    method: "PUT",
                    body: JSON.stringify({ status: e.target.value }),
                });
                showToast(`Status updated to "${e.target.value}".`);
                await openDetailModal(currentDetailDocId);
                await refreshCurrentPage();
            } catch (err) {
                showToast(err.message, true);
            }
        });
    }

    const detailReviewer = document.getElementById("detailReviewerSelect");
    if (detailReviewer) {
        detailReviewer.addEventListener("change", async (e) => {
            if (!currentDetailDocId) return;
            try {
                await apiFetch(`/api/documents/${currentDetailDocId}`, {
                    method: "PUT",
                    body: JSON.stringify({ reviewer_id: e.target.value || null }),
                });
                showToast("Assigned reviewer updated.");
                await openDetailModal(currentDetailDocId);
                await refreshCurrentPage();
            } catch (err) {
                showToast(err.message, true);
            }
        });
    }

    const detailTagForm = document.getElementById("detailTagForm");
    if (detailTagForm) {
        detailTagForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!currentDetailDocId) return;
            const input = document.getElementById("detailTagInput");
            const tagName = input.value.trim();
            if (!tagName) return;

            try {
                await apiFetch(`/api/documents/${currentDetailDocId}/tags`, {
                    method: "POST",
                    body: JSON.stringify({ tag_name: tagName }),
                });
                input.value = "";
                showToast(`Tag "${tagName}" added.`);
                await openDetailModal(currentDetailDocId);
                await refreshCurrentPage();
            } catch (err) {
                showToast(err.message, true);
            }
        });
    }

    const detailCommentForm = document.getElementById("detailCommentForm");
    if (detailCommentForm) {
        detailCommentForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!currentDetailDocId) return;
            const input = document.getElementById("detailCommentInput");
            const authorSelect = document.getElementById("detailCommentAuthor");
            const content = input.value.trim();
            if (!content) return;

            try {
                await apiFetch(`/api/documents/${currentDetailDocId}/comments`, {
                    method: "POST",
                    body: JSON.stringify({
                        content,
                        reviewer_id: authorSelect.value || null,
                    }),
                });
                input.value = "";
                showToast("Comment posted.");
                await openDetailModal(currentDetailDocId);
                await refreshCurrentPage();
            } catch (err) {
                showToast(err.message, true);
            }
        });
    }

    // Close modals when clicking backdrop
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
        backdrop.addEventListener("click", (e) => {
            if (e.target === backdrop) {
                closeModal(backdrop.id);
            }
        });
    });
}

async function refreshCurrentPage() {
    const page = document.body.dataset.page;
    if (page === "dashboard") await loadDashboard();
    else if (page === "documents") await loadDocuments();
    else if (page === "review") await loadWorkflowBoard();
    else if (page === "reviewers") await loadReviewersPage();
    else if (page === "comments") await loadCommentsList();
    else if (page === "history") await loadHistoryPage();
}

async function openDocumentModal(docId = null) {
    const form = document.getElementById("documentForm");
    form.reset();
    document.getElementById("docFormId").value = "";
    document.getElementById("docModalTitle").textContent = "Add New Document";
    document.getElementById("docSubmitBtn").textContent = "Save Document";
    await loadReviewersCache();

    if (docId) {
        try {
            const data = await apiFetch(`/api/documents/${docId}`);
            const doc = data.document;
            document.getElementById("docFormId").value = doc.id;
            document.getElementById("docModalTitle").textContent = "Edit Document";
            document.getElementById("docSubmitBtn").textContent = "Update Document";
            document.getElementById("docTitle").value = doc.title;
            document.getElementById("docDescription").value = doc.description;
            document.getElementById("docCategory").value = doc.category;
            document.getElementById("docPriority").value = doc.priority;
            document.getElementById("docStatus").value = doc.status;
            document.getElementById("docReviewer").value = doc.reviewer_id || "";
            document.getElementById("docDueDate").value = doc.due_date || "";
            document.getElementById("docTags").value = (doc.tags || []).join(", ");
        } catch (err) {
            showToast(err.message, true);
            return;
        }
    }

    openModal("documentModal");
}

async function handleDocumentFormSubmit(e) {
    e.preventDefault();
    const docId = document.getElementById("docFormId").value;
    const payload = {
        title: document.getElementById("docTitle").value.trim(),
        description: document.getElementById("docDescription").value.trim(),
        category: document.getElementById("docCategory").value,
        priority: document.getElementById("docPriority").value,
        status: document.getElementById("docStatus").value,
        due_date: document.getElementById("docDueDate").value || null,
        reviewer_id: document.getElementById("docReviewer").value || null,
        tags: document.getElementById("docTags").value
            .split(",")
            .map((t) => t.trim())
            .filter(Boolean),
    };

    try {
        if (docId) {
            await apiFetch(`/api/documents/${docId}`, {
                method: "PUT",
                body: JSON.stringify(payload),
            });
            showToast("Document updated successfully.");
        } else {
            await apiFetch("/api/documents", {
                method: "POST",
                body: JSON.stringify(payload),
            });
            showToast("Document created successfully.");
        }
        closeModal("documentModal");
        await refreshCurrentPage();
    } catch (err) {
        showToast(err.message, true);
    }
}

async function deleteDocument(docId, title) {
    if (!confirm(`Delete "${title}" permanently? This action cannot be undone.`)) return;
    try {
        await apiFetch(`/api/documents/${docId}`, { method: "DELETE" });
        showToast("Document deleted.");
        await refreshCurrentPage();
    } catch (err) {
        showToast(err.message, true);
    }
}

async function openDetailModal(docId) {
    currentDetailDocId = docId;
    try {
        const data = await apiFetch(`/api/documents/${docId}`);
        const doc = data.document;

        document.getElementById("detailCategoryBadge").textContent = doc.category;
        document.getElementById("detailTitle").textContent = doc.title;
        document.getElementById("detailDescription").textContent = doc.description;
        document.getElementById("detailStatusSelect").value = doc.status;
        document.getElementById("detailPriorityBadge").innerHTML = priorityBadge(doc.priority);
        document.getElementById("detailReviewerSelect").value = doc.reviewer_id || "";
        document.getElementById("detailDueDate").innerHTML = dueDateBadge(doc);

        // Tags
        const tagsWrap = document.getElementById("detailTagsList");
        if (doc.tags && doc.tags.length > 0) {
            tagsWrap.innerHTML = doc.tags
                .map(
                    (tag) => `
                    <span class="tag-chip">
                        ${escapeHtml(tag)}
                        <button type="button" class="tag-remove-btn" onclick="removeTagFromDetail(${doc.id}, '${escapeHtml(tag).replace(/'/g, "\\'")}')" title="Remove tag">&times;</button>
                    </span>`
                )
                .join("");
        } else {
            tagsWrap.innerHTML = `<span class="muted-hint">No tags attached yet.</span>`;
        }

        // Comments
        const comments = doc.comments || [];
        document.getElementById("detailCommentCount").textContent = comments.length;
        const commentsList = document.getElementById("detailCommentsList");
        if (comments.length > 0) {
            commentsList.innerHTML = comments
                .map(
                    (c) => `
                    <div class="comment-card">
                        <div class="comment-card-header">
                            <span class="comment-author">${escapeHtml(c.author_name)}</span>
                            <span class="comment-date">${escapeHtml(c.created_at)}</span>
                        </div>
                        <p class="comment-text">${escapeHtml(c.content)}</p>
                    </div>`
                )
                .join("");
        } else {
            commentsList.innerHTML = `<p class="muted-hint" style="margin-top: 10px;">No comments yet. Add the first review note above.</p>`;
        }

        // Activity History
        const history = doc.history || [];
        const historyList = document.getElementById("detailHistoryList");
        if (history.length > 0) {
            historyList.innerHTML = history
                .map(
                    (h) => `
                    <div class="timeline-item">
                        <span class="timeline-dot"></span>
                        <div>
                            <div class="timeline-title">${escapeHtml(h.action)}</div>
                            <div class="timeline-details">${escapeHtml(h.details)}</div>
                            <div class="timeline-meta">${escapeHtml(h.performed_by)} &bull; ${escapeHtml(h.created_at)}</div>
                        </div>
                    </div>`
                )
                .join("");
        } else {
            historyList.innerHTML = `<p class="muted-hint">No activity recorded.</p>`;
        }

        const editBtn = document.getElementById("detailEditBtn");
        editBtn.onclick = () => {
            closeModal("detailModal");
            openDocumentModal(doc.id);
        };

        openModal("detailModal");
    } catch (err) {
        showToast(err.message, true);
    }
}

async function removeTagFromDetail(docId, tagName) {
    try {
        await apiFetch(`/api/documents/${docId}/tags/${encodeURIComponent(tagName)}`, {
            method: "DELETE",
        });
        showToast(`Tag "${tagName}" removed.`);
        await openDetailModal(docId);
        await refreshCurrentPage();
    } catch (err) {
        showToast(err.message, true);
    }
}

// ==========================================================================
// 1. Dashboard Page
// ==========================================================================

async function loadDashboard() {
    try {
        const data = await apiFetch("/api/dashboard");
        const { stats, urgent_documents, recent_activity, category_breakdown } = data;

        document.getElementById("statTotal").textContent = stats.total_documents;
        document.getElementById("statPending").textContent = stats.pending_reviews;
        document.getElementById("statApproved").textContent = stats.approved_documents;
        document.getElementById("statUrgent").textContent = stats.high_priority;
        document.getElementById("statInReviewMeta").textContent = `${stats.in_review} currently in review`;
        document.getElementById("statChangesMeta").textContent = `${stats.changes_required} requiring changes`;

        // Urgent Documents Table
        const urgentBody = document.getElementById("urgentDocsBody");
        if (urgent_documents.length === 0) {
            urgentBody.innerHTML = `<tr><td colspan="7" class="empty-cell">No urgent documents requiring immediate attention.</td></tr>`;
        } else {
            urgentBody.innerHTML = urgent_documents
                .map(
                    (doc) => `
                    <tr>
                        <td>
                            <a class="doc-title-link" onclick="openDetailModal(${doc.id})">${escapeHtml(doc.title)}</a>
                            <div class="doc-desc-preview">${escapeHtml(doc.description)}</div>
                        </td>
                        <td><span class="badge badge-category">${escapeHtml(doc.category)}</span></td>
                        <td>${doc.reviewer_name ? escapeHtml(doc.reviewer_name) : '<span class="muted-hint">Unassigned</span>'}</td>
                        <td>${dueDateBadge(doc)}</td>
                        <td>${priorityBadge(doc.priority)}</td>
                        <td>${statusBadge(doc.status)}</td>
                        <td class="text-right">
                            <button class="btn btn-secondary btn-sm" onclick="openDetailModal(${doc.id})">Review</button>
                        </td>
                    </tr>`
                )
                .join("");
        }

        // Review Pipeline Analytics Bar
        const totalDocs = stats.total_documents || 1;
        const stages = [
            { label: "Pending", count: stats.pending_reviews, dotClass: "dot-pending", segClass: "seg-pending" },
            { label: "In Review", count: stats.in_review, dotClass: "dot-review", segClass: "seg-review" },
            { label: "Changes Required", count: stats.changes_required, dotClass: "dot-changes", segClass: "seg-changes" },
            { label: "Approved", count: stats.approved_documents, dotClass: "dot-approved", segClass: "seg-approved" },
        ];
        const stackedBar = document.getElementById("statusStackedBar");
        const statusLegend = document.getElementById("statusAnalyticsLegend");
        if (stackedBar && statusLegend) {
            stackedBar.innerHTML = stages
                .map((s) => `<div class="stacked-seg ${s.segClass}" style="width: ${(s.count / totalDocs) * 100}%;" title="${s.label}: ${s.count}"></div>`)
                .join("");
            statusLegend.innerHTML = stages
                .map(
                    (s) => `
                    <div class="status-metric-item">
                        <span class="status-metric-left"><span class="dot ${s.dotClass}"></span>${s.label}</span>
                        <strong>${s.count}</strong>
                    </div>`
                )
                .join("");
        }

        // Recent Activity Timeline
        const activityEl = document.getElementById("recentActivityList");
        if (recent_activity.length === 0) {
            activityEl.innerHTML = `<p class="empty-cell">No recent activity.</p>`;
        } else {
            activityEl.innerHTML = recent_activity
                .map(
                    (act) => `
                    <div class="timeline-item">
                        <span class="timeline-dot"></span>
                        <div>
                            <div class="timeline-title">${escapeHtml(act.action)} &mdash; ${escapeHtml(act.document_title)}</div>
                            <div class="timeline-details">${escapeHtml(act.details)}</div>
                            <div class="timeline-meta">${escapeHtml(act.performed_by)} &bull; ${escapeHtml(act.created_at)}</div>
                        </div>
                    </div>`
                )
                .join("");
        }

        // Category Breakdown
        const catEl = document.getElementById("categoryBreakdown");
        if (category_breakdown.length === 0) {
            catEl.innerHTML = `<p class="empty-cell">No documents available.</p>`;
        } else {
            const total = stats.total_documents || 1;
            catEl.innerHTML = category_breakdown
                .map((cat) => {
                    const pct = Math.round((cat.count / total) * 100);
                    return `
                        <div class="cat-bar-item">
                            <div class="cat-bar-top">
                                <span>${escapeHtml(cat.category)}</span>
                                <span>${cat.count} (${pct}%)</span>
                            </div>
                            <div class="cat-bar-track">
                                <div class="cat-bar-fill" style="width: ${pct}%;"></div>
                            </div>
                        </div>`;
                })
                .join("");
        }
    } catch (err) {
        showToast(err.message, true);
    }
}

// ==========================================================================
// 2. Documents Page
// ==========================================================================

function setupDocumentsFilters() {
    const searchInput = document.getElementById("docSearchInput");
    const statusSel = document.getElementById("filterStatus");
    const catSel = document.getElementById("filterCategory");
    const prioSel = document.getElementById("filterPriority");
    const resetBtn = document.getElementById("resetFiltersBtn");

    let debounceTimer;
    searchInput.addEventListener("input", () => {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(loadDocuments, 220);
    });

    [statusSel, catSel, prioSel].forEach((sel) => sel.addEventListener("change", loadDocuments));

    resetBtn.addEventListener("click", () => {
        searchInput.value = "";
        statusSel.value = "";
        catSel.value = "";
        prioSel.value = "";
        loadDocuments();
    });
}

async function loadDocuments() {
    const params = new URLSearchParams();
    const search = document.getElementById("docSearchInput")?.value.trim();
    const status = document.getElementById("filterStatus")?.value;
    const category = document.getElementById("filterCategory")?.value;
    const priority = document.getElementById("filterPriority")?.value;

    if (search) params.append("search", search);
    if (status) params.append("status", status);
    if (category) params.append("category", category);
    if (priority) params.append("priority", priority);

    try {
        const data = await apiFetch(`/api/documents?${params.toString()}`);
        const docs = data.documents || [];
        document.getElementById("docResultCount").textContent = docs.length;

        const tbody = document.getElementById("documentsTableBody");
        if (docs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No documents match your search or filters.</td></tr>`;
            return;
        }

        tbody.innerHTML = docs
            .map((doc) => {
                const tagsHtml = (doc.tags || [])
                    .map((t) => `<span class="tag-chip">${escapeHtml(t)}</span>`)
                    .join("");

                return `
                    <tr>
                        <td>
                            <a class="doc-title-link" onclick="openDetailModal(${doc.id})">${escapeHtml(doc.title)}</a>
                            <div class="doc-desc-preview">${escapeHtml(doc.description)}</div>
                            ${tagsHtml ? `<div class="tags-wrap">${tagsHtml}</div>` : ""}
                        </td>
                        <td><span class="badge badge-category">${escapeHtml(doc.category)}</span></td>
                        <td>${doc.reviewer_name ? escapeHtml(doc.reviewer_name) : '<span class="muted-hint">Unassigned</span>'}</td>
                        <td>${priorityBadge(doc.priority)}</td>
                        <td>${statusBadge(doc.status)}</td>
                        <td>${dueDateBadge(doc)}</td>
                        <td class="text-right" style="white-space: nowrap;">
                            <button class="btn btn-secondary btn-sm" onclick="openDetailModal(${doc.id})">View</button>
                            <button class="btn btn-secondary btn-sm" onclick="openDocumentModal(${doc.id})">Edit</button>
                            <button class="btn btn-danger btn-sm" onclick="deleteDocument(${doc.id}, '${escapeHtml(doc.title).replace(/'/g, "\\'")}')">Delete</button>
                        </td>
                    </tr>`;
            })
            .join("");
    } catch (err) {
        showToast(err.message, true);
    }
}

// ==========================================================================
// 3. Review Workflow Page
// ==========================================================================

function setupWorkflowSearch() {
    const input = document.getElementById("workflowSearchInput");
    let timer;
    input.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(loadWorkflowBoard, 220);
    });
}

async function loadWorkflowBoard() {
    const search = document.getElementById("workflowSearchInput")?.value.trim();
    const query = search ? `?search=${encodeURIComponent(search)}` : "";

    try {
        const data = await apiFetch(`/api/documents${query}`);
        const docs = data.documents || [];

        const buckets = {
            Pending: [],
            "In Review": [],
            "Changes Required": [],
            Approved: [],
        };

        docs.forEach((d) => {
            if (buckets[d.status]) buckets[d.status].push(d);
        });

        renderWorkflowColumn("colPending", "countPending", buckets["Pending"]);
        renderWorkflowColumn("colInReview", "countInReview", buckets["In Review"]);
        renderWorkflowColumn("colChanges", "countChanges", buckets["Changes Required"]);
        renderWorkflowColumn("colApproved", "countApproved", buckets["Approved"]);
    } catch (err) {
        showToast(err.message, true);
    }
}

function renderWorkflowColumn(colId, countId, docs) {
    const col = document.getElementById(colId);
    const countEl = document.getElementById(countId);
    countEl.textContent = docs.length;

    if (docs.length === 0) {
        col.innerHTML = `<div class="empty-cell" style="padding: 20px 10px;">No documents in this stage.</div>`;
        return;
    }

    col.innerHTML = docs
        .map((doc) => {
            const tagsHtml = (doc.tags || [])
                .slice(0, 3)
                .map((t) => `<span class="tag-chip">${escapeHtml(t)}</span>`)
                .join("");

            return `
                <div class="workflow-card">
                    <div class="workflow-card-top">
                        <span class="badge badge-category">${escapeHtml(doc.category)}</span>
                        ${priorityBadge(doc.priority)}
                    </div>
                    <div class="workflow-card-title" onclick="openDetailModal(${doc.id})">${escapeHtml(doc.title)}</div>
                    ${tagsHtml ? `<div class="tags-wrap">${tagsHtml}</div>` : ""}
                    <div class="workflow-card-meta">
                        <span>${doc.reviewer_name ? escapeHtml(doc.reviewer_name) : "Unassigned"}</span>
                        <span>${doc.comment_count || 0} notes</span>
                    </div>
                    <div class="workflow-card-actions">
                        <select class="form-control form-control-sm" onchange="quickUpdateStatus(${doc.id}, this.value)" aria-label="Change status">
                            <option value="Pending" ${doc.status === "Pending" ? "selected" : ""}>Pending</option>
                            <option value="In Review" ${doc.status === "In Review" ? "selected" : ""}>In Review</option>
                            <option value="Changes Required" ${doc.status === "Changes Required" ? "selected" : ""}>Changes Required</option>
                            <option value="Approved" ${doc.status === "Approved" ? "selected" : ""}>Approved</option>
                        </select>
                        <button class="btn btn-secondary btn-sm" onclick="openDetailModal(${doc.id})">Inspect</button>
                    </div>
                </div>`;
        })
        .join("");
}

async function quickUpdateStatus(docId, newStatus) {
    try {
        await apiFetch(`/api/documents/${docId}`, {
            method: "PUT",
            body: JSON.stringify({ status: newStatus }),
        });
        showToast(`Moved document to "${newStatus}".`);
        await loadWorkflowBoard();
    } catch (err) {
        showToast(err.message, true);
    }
}

// ==========================================================================
// 4. Reviewers Page
// ==========================================================================

function setupReviewerForm() {
    const form = document.getElementById("reviewerForm");
    if (!form) return;
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const revId = document.getElementById("reviewerFormId").value;
        const payload = {
            name: document.getElementById("revName").value.trim(),
            email: document.getElementById("revEmail").value.trim(),
            role: document.getElementById("revRole").value.trim(),
            department: document.getElementById("revDepartment").value.trim(),
        };

        try {
            if (revId) {
                await apiFetch(`/api/reviewers/${revId}`, {
                    method: "PUT",
                    body: JSON.stringify(payload),
                });
                showToast("Reviewer updated.");
            } else {
                await apiFetch("/api/reviewers", {
                    method: "POST",
                    body: JSON.stringify(payload),
                });
                showToast("Reviewer added to team.");
            }
            closeModal("reviewerModal");
            await loadReviewersCache();
            await loadReviewersPage();
        } catch (err) {
            showToast(err.message, true);
        }
    });
}

function openReviewerModal(reviewer = null) {
    const form = document.getElementById("reviewerForm");
    form.reset();
    document.getElementById("reviewerFormId").value = "";
    document.getElementById("reviewerModalTitle").textContent = "Add Legal Reviewer";

    if (reviewer) {
        document.getElementById("reviewerFormId").value = reviewer.id;
        document.getElementById("reviewerModalTitle").textContent = "Edit Reviewer";
        document.getElementById("revName").value = reviewer.name;
        document.getElementById("revEmail").value = reviewer.email;
        document.getElementById("revRole").value = reviewer.role;
        document.getElementById("revDepartment").value = reviewer.department;
    }
    openModal("reviewerModal");
}

async function loadReviewersPage() {
    try {
        const data = await apiFetch("/api/reviewers");
        const reviewers = data.reviewers || [];
        const grid = document.getElementById("reviewersGrid");

        if (reviewers.length === 0) {
            grid.innerHTML = `<div class="card empty-cell">No reviewers added yet. Click "Add Reviewer" to build your legal team.</div>`;
            return;
        }

        grid.innerHTML = reviewers
            .map((r) => {
                const initials = r.name
                    .split(" ")
                    .filter((part) => !part.endsWith("."))
                    .slice(0, 2)
                    .map((p) => p[0])
                    .join("")
                    .toUpperCase();

                const activeReviews = r.pending_count + r.in_review_count + r.changes_count;
                const revJson = JSON.stringify(r).replace(/'/g, "&#39;");

                return `
                    <div class="reviewer-card">
                        <div class="reviewer-header">
                            <div class="reviewer-identity">
                                <div class="reviewer-avatar">${escapeHtml(initials || "LR")}</div>
                                <div>
                                    <div class="reviewer-name">${escapeHtml(r.name)}</div>
                                    <div class="reviewer-role">${escapeHtml(r.role)}</div>
                                </div>
                            </div>
                            <div style="display: flex; gap: 4px;">
                                <button class="icon-btn" onclick='openReviewerModal(${revJson})' title="Edit reviewer">
                                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                        <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path>
                                        <path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path>
                                    </svg>
                                </button>
                                <button class="icon-btn icon-btn-danger" onclick="deleteReviewer(${r.id}, '${escapeHtml(r.name).replace(/'/g, "\\'")}')" title="Remove reviewer">
                                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                        <polyline points="3 6 5 6 21 6"></polyline>
                                        <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                                    </svg>
                                </button>
                            </div>
                        </div>
                        <div class="reviewer-dept">${escapeHtml(r.department)} &bull; ${escapeHtml(r.email)}</div>
                        <div class="reviewer-stats">
                            <div class="rev-stat-box">
                                <strong>${r.total_assigned}</strong>
                                <span>Assigned</span>
                            </div>
                            <div class="rev-stat-box">
                                <strong>${activeReviews}</strong>
                                <span>Active</span>
                            </div>
                            <div class="rev-stat-box">
                                <strong>${r.approved_count}</strong>
                                <span>Approved</span>
                            </div>
                        </div>
                    </div>`;
            })
            .join("");
    } catch (err) {
        showToast(err.message, true);
    }
}

async function deleteReviewer(id, name) {
    if (!confirm(`Remove ${name} from the review team? Their assigned documents will become unassigned.`)) return;
    try {
        await apiFetch(`/api/reviewers/${id}`, { method: "DELETE" });
        showToast("Reviewer removed.");
        await loadReviewersCache();
        await loadReviewersPage();
    } catch (err) {
        showToast(err.message, true);
    }
}

// ==========================================================================
// 5. Comments Page
// ==========================================================================

async function setupCommentsPage() {
    try {
        const docData = await apiFetch("/api/documents");
        const docs = docData.documents || [];

        const docSelect = document.getElementById("commentDocSelect");
        const filterDoc = document.getElementById("commentFilterDoc");

        docs.forEach((d) => {
            const opt1 = new Option(d.title, d.id);
            const opt2 = new Option(d.title, d.id);
            docSelect.appendChild(opt1);
            filterDoc.appendChild(opt2);
        });

        const form = document.getElementById("pageCommentForm");
        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            const docId = docSelect.value;
            const reviewerId = document.getElementById("commentReviewerSelect").value || null;
            const content = document.getElementById("commentContentInput").value.trim();
            if (!docId || !content) return;

            try {
                await apiFetch(`/api/documents/${docId}/comments`, {
                    method: "POST",
                    body: JSON.stringify({ content, reviewer_id: reviewerId }),
                });
                document.getElementById("commentContentInput").value = "";
                showToast("Comment added to document.");
                await loadCommentsList();
            } catch (err) {
                showToast(err.message, true);
            }
        });

        let timer;
        document.getElementById("commentSearchInput").addEventListener("input", () => {
            clearTimeout(timer);
            timer = setTimeout(loadCommentsList, 220);
        });
        filterDoc.addEventListener("change", loadCommentsList);

        await loadCommentsList();
    } catch (err) {
        showToast(err.message, true);
    }
}

async function loadCommentsList() {
    const params = new URLSearchParams();
    const search = document.getElementById("commentSearchInput")?.value.trim();
    const docId = document.getElementById("commentFilterDoc")?.value;
    if (search) params.append("search", search);
    if (docId) params.append("document_id", docId);

    try {
        const data = await apiFetch(`/api/comments?${params.toString()}`);
        const comments = data.comments || [];
        const container = document.getElementById("allCommentsList");

        if (comments.length === 0) {
            container.innerHTML = `<p class="empty-cell">No comments found.</p>`;
            return;
        }

        container.innerHTML = comments
            .map(
                (c) => `
                <div class="comment-card">
                    <div class="comment-card-header">
                        <div>
                            <span class="comment-author">${escapeHtml(c.author_name)}</span>
                            <span class="comment-date" style="margin-left: 8px;">${escapeHtml(c.created_at)}</span>
                        </div>
                        <button class="icon-btn icon-btn-danger" onclick="deleteComment(${c.id})" title="Delete comment">
                            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                <polyline points="3 6 5 6 21 6"></polyline>
                                <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                            </svg>
                        </button>
                    </div>
                    <a class="comment-doc-ref" onclick="openDetailModal(${c.document_id})">
                        ${escapeHtml(c.document_title)} &bull; ${escapeHtml(c.document_status)}
                    </a>
                    <p class="comment-text">${escapeHtml(c.content)}</p>
                </div>`
            )
            .join("");
    } catch (err) {
        showToast(err.message, true);
    }
}

async function deleteComment(commentId) {
    if (!confirm("Delete this review comment?")) return;
    try {
        await apiFetch(`/api/comments/${commentId}`, { method: "DELETE" });
        showToast("Comment deleted.");
        await loadCommentsList();
    } catch (err) {
        showToast(err.message, true);
    }
}

// ==========================================================================
// 6. Activity History Page
// ==========================================================================

function setupHistoryFilters() {
    const searchInput = document.getElementById("historySearchInput");
    const actionSelect = document.getElementById("historyActionFilter");
    const resetBtn = document.getElementById("resetHistoryBtn");

    let timer;
    searchInput.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(loadHistoryPage, 220);
    });
    actionSelect.addEventListener("change", loadHistoryPage);

    resetBtn.addEventListener("click", () => {
        searchInput.value = "";
        actionSelect.value = "";
        loadHistoryPage();
    });
}

async function loadHistoryPage() {
    const params = new URLSearchParams();
    const search = document.getElementById("historySearchInput")?.value.trim();
    const action = document.getElementById("historyActionFilter")?.value;
    if (search) params.append("search", search);
    if (action) params.append("action", action);

    try {
        const data = await apiFetch(`/api/history?${params.toString()}`);
        const history = data.history || [];
        document.getElementById("historyCount").textContent = history.length;

        const tbody = document.getElementById("historyTableBody");
        if (history.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" class="empty-cell">No matching activity records found.</td></tr>`;
            return;
        }

        tbody.innerHTML = history
            .map(
                (h) => `
                <tr>
                    <td style="white-space: nowrap; color: var(--text-muted); font-size: 0.82rem;">${escapeHtml(h.created_at)}</td>
                    <td><span class="badge badge-category">${escapeHtml(h.action)}</span></td>
                    <td>
                        ${
                            h.document_id
                                ? `<a class="doc-title-link" onclick="openDetailModal(${h.document_id})">${escapeHtml(h.document_title)}</a>`
                                : `<strong>${escapeHtml(h.document_title)}</strong>`
                        }
                    </td>
                    <td>${escapeHtml(h.details)}</td>
                    <td style="white-space: nowrap; font-weight: 500;">${escapeHtml(h.performed_by)}</td>
                </tr>`
            )
            .join("");
    } catch (err) {
        showToast(err.message, true);
    }
}
