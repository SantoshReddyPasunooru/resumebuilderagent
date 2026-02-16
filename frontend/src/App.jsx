import { useEffect, useState } from "react";

const API = "";

async function postJson(url, body) {
  const res = await fetch(`${API}${url}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

export default function App() {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loggedIn, setLoggedIn] = useState(false);
  const [jobDescription, setJobDescription] = useState("");
  const [previewText, setPreviewText] = useState("");
  const [docxUrl, setDocxUrl] = useState("");
  const [pdfUrl, setPdfUrl] = useState("");
  const [ats, setAts] = useState({ before: null, after: null });
  const [loading, setLoading] = useState(false);
  const [msg, setMsg] = useState("");
  const [regStart, setRegStart] = useState(null);
  const [genStart, setGenStart] = useState(null);
  const [nowTick, setNowTick] = useState(Date.now());
  const [filters, setFilters] = useState({
    companies: [],
    projects: [],
    company_point_counts: {},
    project_point_counts: {}
  });

  const [reg, setReg] = useState({
    email: "",
    password: "",
    confirm_password: "",
    first_name: "",
    middle_name: "",
    last_name: "",
    phone: "",
    gender: "Male"
  });
  const [templateResume, setTemplateResume] = useState(null);

  const onLogin = async () => {
    setLoading(true);
    setMsg("");
    try {
      const loginRes = await postJson("/api/auth/login", { email, password });
      if (loginRes.filters) {
        setFilters({
          companies: loginRes.filters.companies || [],
          projects: loginRes.filters.projects || [],
          company_point_counts: loginRes.filters.company_point_counts || {},
          project_point_counts: loginRes.filters.project_point_counts || {}
        });
      }
      setLoggedIn(true);
    } catch (e) {
      setMsg(e.message);
    } finally {
      setLoading(false);
    }
  };

  const onRegister = async () => {
    setLoading(true);
    setRegStart(Date.now());
    setMsg("");
    try {
      await postJson("/api/auth/register", reg);
      setEmail(reg.email);
      setPassword(reg.password);
      setLoggedIn(true);
    } catch (e) {
      setMsg(e.message);
    } finally {
      setRegStart(null);
      setLoading(false);
    }
  };

  const onGenerate = async () => {
    setLoading(true);
    setGenStart(Date.now());
    setMsg("");
    try {
      const data = await postJson("/api/resume/generate", {
        email,
        password,
        job_description: jobDescription,
        company_point_counts: filters.company_point_counts,
        project_point_counts: filters.project_point_counts
      });
      setPreviewText(data.preview_text || "");
      setDocxUrl(data.docx_url || "");
      setPdfUrl(data.pdf_url || "");
      setAts({ before: data.ats_before, after: data.ats_after });
    } catch (e) {
      setMsg(e.message);
    } finally {
      setGenStart(null);
      setLoading(false);
    }
  };

  const onSetupTemplate = async () => {
    if (!templateResume) {
      setMsg("Upload resume DOCX to setup template.");
      return;
    }
    setLoading(true);
    setMsg("");
    try {
      const form = new FormData();
      form.append("email", email);
      form.append("password", password);
      form.append("resume", templateResume);
      const res = await fetch("/api/template/setup", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Template setup failed");
      setFilters({
        companies: data.filters?.companies || [],
        projects: data.filters?.projects || [],
        company_point_counts: data.filters?.company_point_counts || {},
        project_point_counts: data.filters?.project_point_counts || {}
      });
      setMsg("Template setup complete.");
    } catch (e) {
      setMsg(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const id = setInterval(() => setNowTick(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const formatSecs = (s) => {
    const secs = Math.max(0, Math.floor(s));
    const m = Math.floor(secs / 60);
    const r = secs % 60;
    return `${m}:${String(r).padStart(2, "0")}`;
  };

  const setCompanyCount = (slug, value) => {
    const n = Math.max(0, Math.min(12, Number(value) || 0));
    setFilters((prev) => ({
      ...prev,
      company_point_counts: { ...prev.company_point_counts, [slug]: n }
    }));
  };

  const setProjectCount = (slug, value) => {
    const n = Math.max(0, Math.min(12, Number(value) || 0));
    setFilters((prev) => ({
      ...prev,
      project_point_counts: { ...prev.project_point_counts, [slug]: n }
    }));
  };

  if (!loggedIn) {
    return (
      <div className="page">
        <h1>Resume ATS Platform</h1>
        <p className="subtitle">Login or register to generate ATS-optimized resumes.</p>
        <div className="grid">
          <section className="card">
            <h2>Testimonials</h2>
            <ul>
              <li>ATS-focused tailoring improved callback quality.</li>
              <li>Template workflow reduced resume edit time significantly.</li>
              <li>Role-specific versions generated faster with less manual work.</li>
            </ul>
          </section>
          <section className="card">
            <div className="tabs">
              <button className={mode === "login" ? "active" : ""} onClick={() => setMode("login")}>Login</button>
              <button className={mode === "register" ? "active" : ""} onClick={() => setMode("register")}>Register</button>
            </div>
            {mode === "login" ? (
              <>
                <input placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
                <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
                <button onClick={onLogin} disabled={loading}>{loading ? "Please wait..." : "Continue Login"}</button>
              </>
            ) : (
              <>
                <input placeholder="Email" value={reg.email} onChange={(e) => setReg({ ...reg, email: e.target.value })} />
                <div className="row">
                  <input type="password" placeholder="Password" value={reg.password} onChange={(e) => setReg({ ...reg, password: e.target.value })} />
                  <input type="password" placeholder="Confirm Password" value={reg.confirm_password} onChange={(e) => setReg({ ...reg, confirm_password: e.target.value })} />
                </div>
                <div className="row3">
                  <input placeholder="First Name" value={reg.first_name} onChange={(e) => setReg({ ...reg, first_name: e.target.value })} />
                  <input placeholder="Middle Name" value={reg.middle_name} onChange={(e) => setReg({ ...reg, middle_name: e.target.value })} />
                  <input placeholder="Last Name" value={reg.last_name} onChange={(e) => setReg({ ...reg, last_name: e.target.value })} />
                </div>
                <div className="row">
                  <input placeholder="Phone" value={reg.phone} onChange={(e) => setReg({ ...reg, phone: e.target.value })} />
                  <select value={reg.gender} onChange={(e) => setReg({ ...reg, gender: e.target.value })}>
                    <option>Male</option>
                    <option>Female</option>
                    <option>Other</option>
                  </select>
                </div>
                <button onClick={onRegister} disabled={loading}>{loading ? "Please wait..." : "Create Account"}</button>
                {regStart && (
                  <p>
                    Estimated time: ~0:45 | Elapsed: {formatSecs((nowTick - regStart) / 1000)} | Remaining:{" "}
                    {formatSecs(45 - (nowTick - regStart) / 1000)}
                  </p>
                )}
              </>
            )}
            {msg && <p className="error">{msg}</p>}
          </section>
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      <h1>ATS Resume Generator</h1>
      <p className="subtitle">{email}</p>
      <div className="grid">
        <section className="card">
          <h2>Job Description</h2>
          <div className="filters">
            <h3>Template Setup (DOCX)</h3>
            <input type="file" accept=".docx" onChange={(e) => setTemplateResume(e.target.files?.[0] || null)} />
            <button onClick={onSetupTemplate} disabled={loading}>
              {loading ? "Please wait..." : "Setup / Refresh Template"}
            </button>
          </div>
          <div className="filters">
            <h3>Point Filters</h3>
            {filters.companies.map((slug) => (
              <div className="row" key={`c-${slug}`}>
                <label>{slug}</label>
                <input
                  type="number"
                  min="0"
                  max="12"
                  value={filters.company_point_counts[slug] ?? 0}
                  onChange={(e) => setCompanyCount(slug, e.target.value)}
                />
              </div>
            ))}
            {filters.projects.map((slug) => (
              <div className="row" key={`p-${slug}`}>
                <label>{slug}</label>
                <input
                  type="number"
                  min="0"
                  max="12"
                  value={filters.project_point_counts[slug] ?? 0}
                  onChange={(e) => setProjectCount(slug, e.target.value)}
                />
              </div>
            ))}
          </div>
          <textarea value={jobDescription} onChange={(e) => setJobDescription(e.target.value)} rows={20} />
          <button onClick={onGenerate} disabled={loading}>{loading ? "Generating..." : "Generate ATS High Resume"}</button>
          {genStart && (
            <p>
              Estimated time: ~0:35 | Elapsed: {formatSecs((nowTick - genStart) / 1000)} | Remaining:{" "}
              {formatSecs(35 - (nowTick - genStart) / 1000)}
            </p>
          )}
          {ats.before !== null && <p>ATS Before: {ats.before} | ATS After: {ats.after}</p>}
          {msg && <p className="error">{msg}</p>}
        </section>
        <section className="card">
          <h2>Generated Resume Preview</h2>
          {pdfUrl ? (
            <iframe title="PDF Preview" src={pdfUrl} className="pdf" />
          ) : (
            <p>No PDF preview yet.</p>
          )}
          <div className="row">
            {docxUrl && <a className="btn" href={docxUrl} download>Download DOCX</a>}
            {pdfUrl && <a className="btn" href={pdfUrl} download>Download PDF</a>}
          </div>
        </section>
      </div>
    </div>
  );
}
