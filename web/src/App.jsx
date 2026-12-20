import React, { useEffect, useState, useCallback } from "react";

const CATEGORY_LABELS = {
  functionality: "Functionality (20%)",
  code_quality: "Code Quality (20%)",
  security: "Security (20%)",
  performance: "Performance (20%)",
  architecture_docs: "Architecture & Docs (20%)",
};

function statusBadgeClass(status) {
  switch ((status || "").toLowerCase()) {
    case "passed":
    case "completed":
    case "approved":
      return "bg-emerald-100 text-emerald-800 border-emerald-200";
    case "failed":
    case "rejected":
    case "dead_lettered":
      return "bg-rose-100 text-rose-800 border-rose-200";
    case "warning":
    case "needs_manual_review":
    case "awaiting review":
    case "changes_requested":
      return "bg-amber-100 text-amber-800 border-amber-200";
    default:
      return "bg-sky-100 text-sky-800 border-sky-200";
  }
}

function bandColor(band) {
  if (band === "Excellent") return "text-emerald-700 bg-emerald-50 border-emerald-200";
  if (band === "Good") return "text-sky-700 bg-sky-50 border-sky-200";
  if (band === "Needs improvement") return "text-amber-700 bg-amber-50 border-amber-200";
  return "text-rose-700 bg-rose-50 border-rose-200";
}

export default function App() {
  const [role, setRole] = useState("student");
  const [userId, setUserId] = useState("student-demo");
  const [activeTab, setActiveTab] = useState("submit"); // submit | verify | reviewer
  const [tasks, setTasks] = useState([]);
  const [samples, setSamples] = useState([]);

  // Submission state
  const [taskId, setTaskId] = useState("task-python-intern-01");
  const [githubUrl, setGithubUrl] = useState("https://github.com/samples/perfect-repo");
  const [branch, setBranch] = useState("main");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [submittedJob, setSubmittedJob] = useState(null);
  const [mySubmissions, setMySubmissions] = useState([]);

  // Verification / Report state
  const [verifyJobId, setVerifyJobId] = useState("");
  const [jobStatus, setJobStatus] = useState(null);
  const [report, setReport] = useState(null);
  const [reportError, setReportError] = useState("");
  const [codeQualityExpanded, setCodeQualityExpanded] = useState(false);

  // Reviewer state
  const [triageFilter, setTriageFilter] = useState("all");
  const [queueItems, setQueueItems] = useState([]);
  const [reviewDecision, setReviewDecision] = useState("approved");
  const [reviewReason, setReviewReason] = useState("");
  const [scoreOverride, setScoreOverride] = useState("");
  const [reviewFeedback, setReviewFeedback] = useState("");
  const [auditLog, setAuditLog] = useState([]);

  const authHeaders = useCallback(
    () => ({
      "Content-Type": "application/json",
      "X-Student-Id": role === "admin" ? "reviewer-admin-1" : userId,
      "X-User-Role": role,
    }),
    [role, userId]
  );

  // Hash routing for direct verification links: #/verify/<job_id>
  useEffect(() => {
    const syncHash = () => {
      const hash = window.location.hash;
      if (hash.startsWith("#/verify/")) {
        const jid = hash.replace("#/verify/", "").trim();
        if (jid) {
          setVerifyJobId(jid);
          setActiveTab("verify");
        }
      }
    };
    syncHash();
    window.addEventListener("hashchange", syncHash);
    return () => window.removeEventListener("hashchange", syncHash);
  }, []);

  // Load tasks & samples
  useEffect(() => {
    fetch("/api/v1/tasks")
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data) && data.length > 0) {
          setTasks(data);
          setTaskId(data[0].id);
        }
      })
      .catch(() => {});

    fetch("/api/v1/samples")
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data)) setSamples(data);
      })
      .catch(() => {});
  }, []);

  const loadMySubmissions = useCallback(() => {
    fetch("/api/v1/submissions", { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => setMySubmissions(Array.isArray(data) ? data : []))
      .catch(() => {});
  }, [authHeaders]);

  useEffect(() => {
    loadMySubmissions();
  }, [loadMySubmissions]);

  // Poll job status and report when verifying a job_id
  const fetchJobAndReport = useCallback(
    async (jid) => {
      if (!jid) return;
      try {
        const jRes = await fetch(`/api/v1/jobs/${jid}`, { headers: authHeaders() });
        if (jRes.ok) {
          const jData = await jRes.json();
          setJobStatus(jData);
          if (["Awaiting Review", "Completed", "COMPLETED"].includes(jData.status)) {
            const rRes = await fetch(`/api/v1/reports/${jid}`, { headers: authHeaders() });
            if (rRes.ok) {
              setReport(await rRes.json());
              setReportError("");
            }
          } else {
            setReport(null);
          }
        } else {
          const err = await jRes.json().catch(() => ({}));
          setReportError(err.detail || "Unable to fetch job status.");
        }
      } catch (e) {
        setReportError(String(e));
      }
    },
    [authHeaders]
  );

  useEffect(() => {
    if (activeTab !== "verify" || !verifyJobId) return;
    fetchJobAndReport(verifyJobId);
  }, [activeTab, verifyJobId, fetchJobAndReport]);

  useEffect(() => {
    if (activeTab !== "verify" || !verifyJobId) return;
    const isSettled =
      jobStatus && ["Awaiting Review", "Completed", "Failed", "FAILED"].includes(jobStatus.status) && report;
    if (isSettled) return;

    const timer = setInterval(() => {
      fetchJobAndReport(verifyJobId);
    }, 1500);
    return () => clearInterval(timer);
  }, [activeTab, verifyJobId, fetchJobAndReport, jobStatus, report]);

  // Load reviewer queue
  const loadReviewerQueue = useCallback(async () => {
    if (role !== "admin") return;
    const qParam = triageFilter === "all" ? "" : `?queue=${triageFilter}`;
    const res = await fetch(`/api/v1/reviews/queues${qParam}`, { headers: authHeaders() });
    if (res.ok) {
      setQueueItems(await res.json());
    }
  }, [role, triageFilter, authHeaders]);

  useEffect(() => {
    if (activeTab === "reviewer" && role === "admin") {
      loadReviewerQueue();
    }
  }, [activeTab, role, loadReviewerQueue]);

  // Load audit log when viewing a report as admin/reviewer
  useEffect(() => {
    if (role === "admin" && verifyJobId && report) {
      fetch(`/api/v1/reviews/${verifyJobId}/audit`, { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : []))
        .then((d) => setAuditLog(Array.isArray(d) ? d : []))
        .catch(() => {});
    }
  }, [role, verifyJobId, report, authHeaders]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setSubmitError("");
    setSubmittedJob(null);
    try {
      const res = await fetch("/api/v1/submissions", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({ task_id: taskId, github_url: githubUrl, branch }),
      });
      const data = await res.json();
      if (!res.ok) {
        setSubmitError(data.detail || "Submission failed validation.");
      } else {
        setSubmittedJob(data);
        loadMySubmissions();
      }
    } catch (err) {
      setSubmitError(String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleResubmit = async (submissionId) => {
    const res = await fetch(`/api/v1/submissions/${submissionId}/resubmit`, {
      method: "POST",
      headers: authHeaders(),
    });
    if (res.ok) {
      const data = await res.json();
      setVerifyJobId(data.job_id);
      window.location.hash = `#/verify/${data.job_id}`;
      setReport(null);
      fetchJobAndReport(data.job_id);
    }
  };

  const handleDownloadReport = async (format = "md") => {
    if (!report) return;
    const res = await fetch(`/api/v1/reports/${report.job_id}/download?format=${format}`, {
      headers: authHeaders(),
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `evaluation-report-${report.job_id.slice(0, 8)}.${format}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  const handleReviewSubmit = async (e) => {
    e.preventDefault();
    setReviewFeedback("");
    const body = {
      decision: reviewDecision,
      reason: reviewReason,
      score_override: reviewDecision === "override" && scoreOverride ? parseFloat(scoreOverride) : null,
    };
    const res = await fetch(`/api/v1/reviews/${verifyJobId}`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      setReviewFeedback(`Error: ${data.detail || "Review failed"}`);
    } else {
      setReviewFeedback(`Saved: ${data.decision} (Certificate Eligible: ${data.certificate_eligible ? "YES" : "NO"})`);
      setReviewReason("");
      fetchJobAndReport(verifyJobId);
      loadReviewerQueue();
    }
  };

  const verificationUrl = submittedJob
    ? `${window.location.origin}/#/verify/${submittedJob.job_id}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Navigation */}
      <header className="bg-slate-900 text-white shadow">
        <div className="max-w-6xl mx-auto px-4 py-4 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-bold tracking-tight">
              AI-Powered GitHub Repository Validation
            </h1>
            <p className="text-xs text-slate-300">
              Background Evaluation • Sandboxed Checks • Evidence-Based Scoring & Human Review
            </p>
          </div>
          <div className="flex items-center gap-3">
            <select
              value={role}
              onChange={(e) => {
                const newRole = e.target.value;
                setRole(newRole);
                if (newRole === "admin") setActiveTab("reviewer");
                else setActiveTab("submit");
              }}
              className="bg-slate-800 text-xs text-white border border-slate-700 rounded px-2.5 py-1.5"
            >
              <option value="student">Role: Student ({userId})</option>
              <option value="admin">Role: Reviewer / Admin</option>
            </select>
            <nav className="flex gap-1.5">
              <button
                onClick={() => setActiveTab("submit")}
                className={`px-3 py-1.5 rounded text-xs font-medium ${
                  activeTab === "submit" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                Submit Repo
              </button>
              {verifyJobId && (
                <button
                  onClick={() => setActiveTab("verify")}
                  className={`px-3 py-1.5 rounded text-xs font-medium ${
                    activeTab === "verify" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  Verification Report
                </button>
              )}
              {role === "admin" && (
                <button
                  onClick={() => setActiveTab("reviewer")}
                  className={`px-3 py-1.5 rounded text-xs font-medium ${
                    activeTab === "reviewer" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  Reviewer Queues
                </button>
              )}
            </nav>
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 py-8 space-y-6">
        {/* TAB 1: SUBMIT REPOSITORY */}
        {activeTab === "submit" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <section className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-6 shadow-sm space-y-5">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">Submit Internship Project</h2>
                <p className="text-sm text-slate-500">
                  Evaluation runs asynchronously in the background. You will receive a single verification link once queued.
                </p>
              </div>

              <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    Assigned Project / Task
                  </label>
                  <select
                    value={taskId}
                    onChange={(e) => setTaskId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
                  >
                    {tasks.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.title} ({t.rubric_version})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                      GitHub Repository URL
                    </label>
                    <input
                      type="text"
                      value={githubUrl}
                      onChange={(e) => setGithubUrl(e.target.value)}
                      placeholder="https://github.com/owner/repository"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
                      required
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                      Branch
                    </label>
                    <input
                      type="text"
                      value={branch}
                      onChange={(e) => setBranch(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
                    />
                  </div>
                </div>

                {/* Quick-fill /samples buttons */}
                <div>
                  <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
                    Local Safe Verification Fixtures (/samples)
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {samples.map((s) => (
                      <button
                        key={s.name}
                        type="button"
                        onClick={() => setGithubUrl(s.github_url)}
                        title={s.description}
                        className={`text-xs px-2.5 py-1 rounded-full border transition ${
                          githubUrl === s.github_url
                            ? "bg-indigo-50 border-indigo-400 text-indigo-700 font-semibold"
                            : "bg-slate-50 border-slate-200 text-slate-700 hover:bg-slate-100"
                        }`}
                      >
                        {s.name}
                      </button>
                    ))}
                  </div>
                </div>

                {submitError && (
                  <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-sm text-rose-700">
                    {submitError}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full sm:w-auto bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-medium text-sm px-5 py-2.5 rounded-lg shadow-sm"
                >
                  {submitting ? "Validating & Queuing..." : "Submit & Run in Background"}
                </button>
              </form>

              {/* ONLY Verification URL Card */}
              {submittedJob && (
                <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-emerald-800">
                      Background Evaluation Dispatched
                    </span>
                    <span className="text-xs font-mono text-emerald-700">
                      Commit: {submittedJob.repository.commit_hash.slice(0, 10)}
                    </span>
                  </div>
                  <p className="text-sm text-emerald-900">
                    Verify live status & evidence report at this link:
                  </p>
                  <div className="flex flex-wrap items-center gap-2 bg-white border border-emerald-200 rounded-lg p-2.5">
                    <a
                      href={`#/verify/${submittedJob.job_id}`}
                      onClick={() => {
                        setVerifyJobId(submittedJob.job_id);
                        setActiveTab("verify");
                      }}
                      className="text-sm font-mono text-indigo-600 hover:underline break-all"
                    >
                      {verificationUrl}
                    </a>
                  </div>
                </div>
              )}
            </section>

            {/* Recent Submissions Sidebar */}
            <aside className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
              <h3 className="text-sm font-semibold text-slate-900">Recent Verification Links</h3>
              {mySubmissions.length === 0 ? (
                <p className="text-xs text-slate-500">No submissions yet.</p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {mySubmissions.map((sub) => (
                    <li key={sub.submission_id} className="py-2.5 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-slate-800 truncate">
                          {sub.repository_owner}/{sub.repository_name}
                        </p>
                        <p className="text-[11px] text-slate-500 font-mono">
                          {sub.commit_hash.slice(0, 8)} • {sub.submission_status}
                        </p>
                      </div>
                      {sub.associated_job_id && (
                        <a
                          href={`#/verify/${sub.associated_job_id}`}
                          onClick={() => {
                            setVerifyJobId(sub.associated_job_id);
                            setActiveTab("verify");
                          }}
                          className="shrink-0 text-xs font-medium text-indigo-600 hover:underline"
                        >
                          Verify →
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </aside>
          </div>
        )}

        {/* TAB 2: VERIFICATION LINK / EVIDENCE REPORT */}
        {activeTab === "verify" && (
          <div className="space-y-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
              <div>
                <p className="text-xs font-mono text-slate-500">Verification Job ID: {verifyJobId}</p>
                <div className="flex items-center gap-2 mt-1">
                  <h2 className="text-lg font-bold text-slate-900">
                    {report ? `${report.github_url}` : "Background Evaluation Progress"}
                  </h2>
                  {jobStatus && (
                    <span className={`text-xs font-semibold px-2.5 py-0.5 rounded-full border ${statusBadgeClass(jobStatus.status)}`}>
                      {jobStatus.status}
                    </span>
                  )}
                </div>
              </div>
              {report && (
                <div className="flex items-center gap-3">
                  <span
                    className={`text-xs font-bold px-3 py-1.5 rounded-lg border ${
                      report.certificate_eligible
                        ? "bg-emerald-50 text-emerald-800 border-emerald-300"
                        : "bg-slate-100 text-slate-700 border-slate-300"
                    }`}
                  >
                    {report.certificate_eligible ? "✓ Certificate Eligible" : "Certificate Pending Human Approval"}
                  </span>
                  <button
                    onClick={() => handleDownloadReport("md")}
                    className="text-xs bg-indigo-600 hover:bg-indigo-700 text-white font-medium px-3 py-1.5 rounded-lg shadow-sm"
                  >
                    Download Report (.md)
                  </button>
                  <button
                    onClick={() => handleDownloadReport("json")}
                    className="text-xs bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 font-medium px-3 py-1.5 rounded-lg"
                  >
                    Export JSON
                  </button>
                  <button
                    onClick={() => handleResubmit(report.submission_id)}
                    className="text-xs bg-slate-900 hover:bg-slate-800 text-white px-3 py-1.5 rounded-lg"
                  >
                    Resubmit
                  </button>
                </div>
              )}
            </div>

            {reportError && (
              <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-700">
                {reportError}
              </div>
            )}

            {!report && !reportError && (
              <div className="bg-white rounded-xl border border-slate-200 p-8 text-center space-y-2">
                <div className="inline-block w-6 h-6 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin" />
                <p className="text-sm font-medium text-slate-700">
                  Running sandbox checks, RAG retrieval, and deterministic scoring in background...
                </p>
                <p className="text-xs text-slate-500">
                  Current state: {jobStatus?.status || "Queued"} (auto-refreshing)
                </p>
              </div>
            )}

            {report && (
              <>
                {/* Alerts: Critical Security Hold / Could Not Run / Plagiarism Flag */}
                {report.has_critical_security_hold && (
                  <div className="p-4 rounded-xl bg-rose-50 border border-rose-300 text-rose-900 text-sm">
                    <strong>CRITICAL SECURITY HOLD:</strong> High-confidence security issue detected (such as leaked credentials or traversal). Human reviewer clearance is required regardless of score.
                  </div>
                )}
                {!report.could_run && (
                  <div className="p-4 rounded-xl bg-amber-50 border border-amber-300 text-amber-900 text-sm">
                    <strong>Could Not Run Project:</strong> {report.could_not_run_reason}
                  </div>
                )}
                {report.plagiarism_report?.flagged && (
                  <div className="p-4 rounded-xl bg-purple-50 border border-purple-300 text-purple-900 text-sm">
                    <strong>Advisory Similarity Flag (Human Review Only):</strong>{" "}
                    {(report.plagiarism_report.max_similarity * 100).toFixed(1)}% token similarity detected with another submission on this project.
                  </div>
                )}

                {/* Score Summary + 5 Categories */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                  <div className={`rounded-xl border p-6 flex flex-col justify-center items-center text-center ${bandColor(report.score_band)}`}>
                    <span className="text-xs font-bold uppercase tracking-wider">Overall Rubric Score</span>
                    <span className="text-5xl font-extrabold my-2">{report.score_total.toFixed(1)}</span>
                    <span className="text-sm font-semibold">{report.score_band}</span>
                    <p className="text-[11px] mt-3 opacity-80 font-mono">
                      Commit {report.commit_hash.slice(0, 10)} • Rubric {report.rubric_version}
                    </p>
                  </div>

                  <div className="md:col-span-2 bg-white rounded-xl border border-slate-200 p-6 space-y-3">
                    <h3 className="text-sm font-semibold text-slate-900">Five-Area Rubric Breakdown</h3>
                    {Object.entries(report.category_scores).map(([cat, val]) => (
                      <div key={cat} className="space-y-1">
                        <div className="flex justify-between text-xs font-medium text-slate-700">
                          <span>{CATEGORY_LABELS[cat] || cat}</span>
                          <span>{Number(val).toFixed(1)} / 100</span>
                        </div>
                        <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
                          <div
                            className="h-full bg-indigo-600 rounded-full"
                            style={{ width: `${Math.min(100, Math.max(0, Number(val)))}%` }}
                          />
                        </div>
                      </div>
                    ))}
                    <p className="text-[11px] text-slate-500 pt-2">
                      Tools: {Object.entries(report.tool_versions).map(([k, v]) => `${k}=${v}`).join(", ")}
                    </p>
                  </div>
                </div>

                {/* 10-Parameter Evaluation Breakdown (Rubric v2.0) / Historical v1.0 Fallback */}
                {Array.isArray(report.parameter_evaluations) && report.parameter_evaluations.length > 0 && (
                  <section className="bg-white rounded-xl border border-slate-200 p-6 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold text-slate-900">
                          {report.evaluation_version === "1.0"
                            ? "12-Parameter Standardized Evaluation (Historical v1.0)"
                            : `10-Parameter Standardized Evaluation (Rubric v${report.evaluation_version || "2.0"})`}
                        </h3>
                        {report.final_report?.["13_final_recommendation"] && (
                          <p className="text-xs text-slate-600 mt-0.5">
                            {report.final_report["13_final_recommendation"]}
                          </p>
                        )}
                      </div>
                      {report.final_report?.["6_total_score_and_percentage"] && (
                        <span className="text-xs font-bold px-2.5 py-1 rounded-lg bg-slate-100 text-slate-800">
                          {report.final_report["6_total_score_and_percentage"].marks_awarded} /{" "}
                          {report.final_report["6_total_score_and_percentage"].max_marks} marks
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      {report.parameter_evaluations.map((p) => {
                        const isV2 = typeof p.name === "string";
                        const title = isV2 ? `${p.id}. ${p.name}` : p.parameter_name;
                        const statusVal = isV2 ? p.status : p.evaluation_status;
                        const awarded = isV2 ? p.score : p.marks_awarded;
                        const maxMarks = isV2 ? p.max_score : p.max_marks;
                        const confVal = isV2 ? p.confidence : p.confidence_level;
                        const evidenceText = isV2
                          ? (Array.isArray(p.evidence) && p.evidence.length > 0 ? p.evidence.join(" | ") : "No evidence recorded")
                          : p.evidence_found;
                        const hasSubs = Array.isArray(p.sub_parameters) && p.sub_parameters.length > 0;
                        const normStatus = (statusVal || "").toUpperCase();
                        const badgeKind =
                          normStatus === "PASS"
                            ? "passed"
                            : normStatus === "FAIL"
                            ? "failed"
                            : "warning";

                        return (
                          <div
                            key={title}
                            className={`border rounded-lg p-3.5 space-y-2 ${
                              hasSubs
                                ? "md:col-span-2 border-indigo-200 bg-indigo-50/30"
                                : "border-slate-200"
                            }`}
                          >
                            <div
                              onClick={hasSubs ? () => setCodeQualityExpanded((prev) => !prev) : undefined}
                              role={hasSubs ? "button" : undefined}
                              tabIndex={hasSubs ? 0 : undefined}
                              onKeyDown={
                                hasSubs
                                  ? (e) => {
                                      if (e.key === "Enter" || e.key === " ") {
                                        e.preventDefault();
                                        setCodeQualityExpanded((prev) => !prev);
                                      }
                                    }
                                  : undefined
                              }
                              className={`flex items-center justify-between gap-2 ${
                                hasSubs ? "cursor-pointer select-none" : ""
                              }`}
                            >
                              <div className="flex items-center gap-2">
                                <span className="text-xs font-bold text-slate-800">{title}</span>
                                {hasSubs && (
                                  <span className="text-[11px] font-medium text-indigo-700 bg-indigo-100 px-2 py-0.5 rounded">
                                    {codeQualityExpanded ? "▼ Collapse 4 Sub-Parameters" : "▶ Expand 4 Sub-Parameters"}
                                  </span>
                                )}
                              </div>
                              <span className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${statusBadgeClass(badgeKind)}`}>
                                {statusVal} • {awarded}/{maxMarks}
                              </span>
                            </div>

                            {p.explanation && <p className="text-xs text-slate-600">{p.explanation}</p>}

                            <p className="text-[11px] text-slate-500">
                              Evidence: {evidenceText} • Confidence: {confVal}
                              {p.human_review_required ? " • Human Review Required" : ""}
                            </p>

                            {/* Expandable 4 Sub-Parameters for Parameter 3 (Code Quality) */}
                            {hasSubs && codeQualityExpanded && (
                              <div className="pt-2 mt-2 border-t border-indigo-200 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                                {p.sub_parameters.map((sub) => {
                                  const subNorm = (sub.status || "").toUpperCase();
                                  const subBadge =
                                    subNorm === "PASS"
                                      ? "passed"
                                      : subNorm === "FAIL"
                                      ? "failed"
                                      : "warning";
                                  return (
                                    <div key={sub.id} className="bg-white border border-slate-200 rounded-md p-3 space-y-1">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="text-xs font-semibold text-slate-800">
                                          {sub.id} {sub.name}
                                        </span>
                                        <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border ${statusBadgeClass(subBadge)}`}>
                                          {sub.status} • {sub.score}/{sub.max_score}
                                        </span>
                                      </div>
                                      <p className="text-[11px] text-slate-500">
                                        Confidence: {sub.confidence}
                                      </p>
                                      <p className="text-[11px] text-slate-600">
                                        Evidence: {(sub.evidence || []).join(" | ") || "None"}
                                      </p>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </section>
                )}

                {/* Human Reviewer Decision Form (Visible to Reviewer/Admin) */}
                {role === "admin" && (
                  <section className="bg-white rounded-xl border border-indigo-200 p-6 space-y-4">
                    <h3 className="text-sm font-bold text-slate-900">Human Reviewer Action & Certificate Gate</h3>
                    <form onSubmit={handleReviewSubmit} className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
                      <div>
                        <label className="block text-xs font-semibold text-slate-600 mb-1">Decision</label>
                        <select
                          value={reviewDecision}
                          onChange={(e) => setReviewDecision(e.target.value)}
                          className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs"
                        >
                          <option value="approved">Approve (Certificate Eligible)</option>
                          <option value="override">Override Score</option>
                          <option value="changes_requested">Request Changes</option>
                          <option value="rejected">Reject</option>
                        </select>
                      </div>
                      {reviewDecision === "override" && (
                        <div>
                          <label className="block text-xs font-semibold text-slate-600 mb-1">New Score (0-100)</label>
                          <input
                            type="number"
                            min="0"
                            max="100"
                            step="0.5"
                            value={scoreOverride}
                            onChange={(e) => setScoreOverride(e.target.value)}
                            className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs"
                            required
                          />
                        </div>
                      )}
                      <div className={reviewDecision === "override" ? "md:col-span-1" : "md:col-span-2"}>
                        <label className="block text-xs font-semibold text-slate-600 mb-1">Mandatory Reason</label>
                        <input
                          type="text"
                          value={reviewReason}
                          onChange={(e) => setReviewReason(e.target.value)}
                          placeholder="Explain approval, override, or required fixes..."
                          className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs"
                          required
                          minLength={5}
                        />
                      </div>
                      <button
                        type="submit"
                        className="bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold px-4 py-2 rounded-lg"
                      >
                        Record Decision
                      </button>
                    </form>
                    {reviewFeedback && (
                      <p className="text-xs font-medium text-indigo-700">{reviewFeedback}</p>
                    )}
                  </section>
                )}

                {/* Evidence-Based Findings */}
                <section className="bg-white rounded-xl border border-slate-200 p-6 space-y-4">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Evidence-Based Findings ({report.findings.length})
                  </h3>
                  <div className="space-y-3">
                    {report.findings.map((f) => (
                      <div key={f.id} className="border border-slate-200 rounded-lg p-4 space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${statusBadgeClass(f.status)}`}>
                              {f.status}
                            </span>
                            <span className="text-xs font-bold text-slate-800">{f.criterion}</span>
                            <span className="text-[11px] text-slate-500">({f.category})</span>
                          </div>
                          <span className="text-[11px] font-mono text-slate-500">
                            {f.tool}@{f.tool_version} • conf: {f.confidence}
                          </span>
                        </div>
                        <p className="text-xs text-slate-700">{f.explanation}</p>
                        <pre className="text-[11px] bg-slate-900 text-slate-100 rounded p-2.5 overflow-x-auto font-mono">
                          {f.evidence}
                        </pre>
                        <div className="flex flex-wrap justify-between text-[11px] text-slate-600 gap-2">
                          <span>
                            Location: <code className="font-mono">{f.file_path || "repo-wide"}</code>
                            {f.line_range ? ` (L${f.line_range[0]}-${f.line_range[1]})` : ""}
                          </span>
                          {f.recommended_action && (
                            <span className="text-indigo-700 font-medium">Fix: {f.recommended_action}</span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>

                {/* Audit Log (Reviewer/Admin) */}
                {role === "admin" && auditLog.length > 0 && (
                  <section className="bg-white rounded-xl border border-slate-200 p-6 space-y-3">
                    <h3 className="text-sm font-semibold text-slate-900">Audit Trail</h3>
                    <div className="space-y-1.5 text-xs font-mono text-slate-600">
                      {auditLog.map((a) => (
                        <div key={a.id} className="flex flex-wrap justify-between border-b border-slate-100 pb-1">
                          <span>
                            [{a.actor_role}:{a.actor_id}] <strong>{a.action}</strong>
                          </span>
                          <span>{a.created_at}</span>
                        </div>
                      ))}
                    </div>
                  </section>
                )}
              </>
            )}
          </div>
        )}

        {/* TAB 3: REVIEWER TRIAGE QUEUES */}
        {activeTab === "reviewer" && role === "admin" && (
          <section className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">Reviewer Triage Queues</h2>
                <p className="text-xs text-slate-500">
                  Only an approved human review grants certificate eligibility.
                </p>
              </div>
              <div className="flex gap-1.5">
                {["all", "needs_review", "clear_pass", "clear_fail", "qc_sample"].map((q) => (
                  <button
                    key={q}
                    onClick={() => setTriageFilter(q)}
                    className={`px-3 py-1 rounded-lg text-xs font-medium border ${
                      triageFilter === q
                        ? "bg-indigo-600 text-white border-indigo-600"
                        : "bg-slate-50 text-slate-700 border-slate-200"
                    }`}
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 pr-3">Student / Repo</th>
                    <th className="py-2 pr-3">Score</th>
                    <th className="py-2 pr-3">Queue</th>
                    <th className="py-2 pr-3">Flags</th>
                    <th className="py-2 pr-3">Cert</th>
                    <th className="py-2">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {queueItems.map((item) => (
                    <tr key={item.job_id}>
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold text-slate-800">{item.student_id}</div>
                        <div className="text-slate-500 font-mono">{item.github_url}</div>
                      </td>
                      <td className="py-2.5 pr-3 font-bold">
                        {item.score_total.toFixed(1)} ({item.score_band})
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className={`px-2 py-0.5 rounded border ${statusBadgeClass(item.triage_queue)}`}>
                          {item.triage_queue}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 space-x-1">
                        {item.has_critical_security_hold && (
                          <span className="px-1.5 py-0.5 bg-rose-100 text-rose-800 rounded">SEC HOLD</span>
                        )}
                        {item.plagiarism_flagged && (
                          <span className="px-1.5 py-0.5 bg-purple-100 text-purple-800 rounded">SIMILARITY</span>
                        )}
                        {item.is_qc_sample && (
                          <span className="px-1.5 py-0.5 bg-sky-100 text-sky-800 rounded">QC SAMPLE</span>
                        )}
                      </td>
                      <td className="py-2.5 pr-3">
                        {item.certificate_eligible ? "✓ Yes" : "No"}
                      </td>
                      <td className="py-2.5">
                        <a
                          href={`#/verify/${item.job_id}`}
                          onClick={() => {
                            setVerifyJobId(item.job_id);
                            setActiveTab("verify");
                          }}
                          className="text-indigo-600 font-semibold hover:underline"
                        >
                          Inspect & Review →
                        </a>
                      </td>
                    </tr>
                  ))}
                  {queueItems.length === 0 && (
                    <tr>
                      <td colSpan="6" className="py-6 text-center text-slate-500">
                        No evaluated submissions in this queue yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
