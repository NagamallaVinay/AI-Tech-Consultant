import { useState, useEffect } from "react";
import axios from "axios";

const IA_API = "/api/ia";

interface Email {
  id: string;
  message_id: string;
  subject: string;
  sender: string;
  recipient: string;
  body_text: string;
  category: string;
  confidence: number;
  reasoning: string;
  labels: string[];
  created_at: string;
}

interface Draft {
  id: string;
  email_id: string;
  version: number;
  body_text: string;
  citations: { chunk_id: string; doc_title: string; snippet: string }[];
  status: string;
  created_at: string;
}

interface AutonomyPolicy {
  category: string;
  max_autonomy: string;
  risk_threshold: number;
  required_approvers: string[];
  consecutive_unchanged: number;
}

export default function InboxTab() {
  const [emails, setEmails] = useState<Email[]>([]);
  const [selectedEmail, setSelectedEmail] = useState<Email | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [policies, setPolicies] = useState<AutonomyPolicy[]>([]);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [categoryFilter, setCategoryFilter] = useState("");

  useEffect(() => {
    loadEmails();
    loadPolicies();
  }, [page, categoryFilter]);

  async function loadEmails() {
    try {
      const params = new URLSearchParams({ page: page.toString(), limit: "20" });
      if (categoryFilter) params.append("category", categoryFilter);
      const res = await axios.get(`${IA_API}/api/v1/emails?${params}`);
      setEmails(res.data.emails);
      setTotalPages(res.data.pagination.pages);
    } catch (e) {
      console.error("Failed to load emails", e);
    }
  }

  async function loadPolicies() {
    try {
      const res = await axios.get(`${IA_API}/api/v1/policies`);
      setPolicies(res.data);
    } catch (e) {
      console.error("Failed to load policies", e);
    }
  }

  async function handleClassify(emailId: string) {
    setLoading(true);
    try {
      const res = await axios.post(`${IA_API}/api/v1/emails/${emailId}/classify`);
      // Refresh emails
      loadEmails();
      alert(`Classified as: ${res.data.category} (${Math.round(res.data.confidence * 100)}%)`);
    } catch (e) {
      console.error("Classification failed", e);
      alert("Classification failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleGenerateDraft(emailId: string) {
    setLoading(true);
    try {
      const res = await axios.post(`${IA_API}/api/v1/emails/${emailId}/draft`);
      setDraft(res.data);
      setSelectedEmail(emails.find(e => e.id === emailId) || null);
    } catch (e) {
      console.error("Draft generation failed", e);
      alert("Draft generation failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleApproveDraft(draftId: string) {
    try {
      await axios.post(`${IA_API}/api/v1/drafts/${draftId}/approve`);
      setDraft(null);
      setSelectedEmail(null);
      loadEmails();
      loadPolicies();
    } catch (e) {
      console.error("Approval failed", e);
      alert("Approval failed");
    }
  }

  async function handleRejectDraft(draftId: string) {
    try {
      await axios.post(`${IA_API}/api/v1/drafts/${draftId}/reject`, { reason: "Rejected via dashboard" });
      setDraft(null);
      setSelectedEmail(null);
      loadEmails();
      loadPolicies();
    } catch (e) {
      console.error("Rejection failed", e);
      alert("Rejection failed");
    }
  }

  const categories = ["inquiry", "complaint", "request", "spam", "internal"];

  return (
    <div>
      <h1 className="page-title">Inbox Agent</h1>
      <label>
        Category{" "}
        <select value={categoryFilter} onChange={(event) => {
          setPage(1);
          setCategoryFilter(event.target.value);
        }}>
          <option value="">All categories</option>
          {categories.map((category) => <option key={category}>{category}</option>)}
        </select>
      </label>
      <div aria-label="Email pages">
        <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
        <span> Page {page} of {Math.max(1, totalPages)} </span>
        <button type="button" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>Next</button>
      </div>


      <div className="grid grid-2" style={{ marginBottom: 24, gap: 16 }}>
        <div className="card">
          <div className="card-header"><div className="card-title">Email Queue</div></div>
          <div className="card-body" style={{ padding: 0 }}>
            <div className="table-container">
              <table>
                <thead>
                  <tr>
                    <th>Subject</th>
                    <th>Sender</th>
                    <th>Category</th>
                    <th>Confidence</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {emails.map(email => (
                    <tr key={email.id}>
                      <td style={{ maxWidth: 250, textOverflow: "ellipsis", overflow: "hidden", whiteSpace: "nowrap" }}>
                        {email.subject}
                      </td>
                      <td>{email.sender}</td>
                      <td>
                        {email.category ? (
                          <span className={`badge ${email.category === "spam" ? "badge-danger" : email.category === "complaint" ? "badge-warning" : "badge-info"}`}>
                            {email.category}
                          </span>
                        ) : (
                          <span className="badge badge-gray">Unclassified</span>
                        )}
                      </td>
                      <td>{email.category ? `${Math.round(email.confidence * 100)}%` : "-"}</td>
                      <td>
                        <div style={{ display: "flex", gap: 4 }}>
                          {!email.category && (
                            <button className="btn btn-secondary btn-sm" onClick={() => handleClassify(email.id)} disabled={loading}>
                              Classify
                            </button>
                          )}
                          {email.category && !draft && (
                            <button className="btn btn-primary btn-sm" onClick={() => handleGenerateDraft(email.id)} disabled={loading}>
                              Draft
                            </button>
                          )}
                          {draft && draft.email_id === email.id && (
                            <>
                              <button className="btn btn-success btn-sm" onClick={() => handleApproveDraft(draft.id)} disabled={loading}>
                                Approve & Send
                              </button>
                              <button className="btn btn-danger btn-sm" onClick={() => handleRejectDraft(draft.id)} disabled={loading}>
                                Reject
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {emails.length === 0 && (
              <div className="empty-state" style={{ padding: 24 }}>
                <p>No emails found</p>
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header"><div className="card-title">Autonomy Policies</div></div>
          <div className="card-body" style={{ padding: 0 }}>
            <div className="table-container">
              <table>
                <thead>
                  <tr>
                    <th>Category</th>
                    <th>Max Autonomy</th>
                    <th>Risk Threshold</th>
                    <th>Consecutive Unchanged</th>
                    <th>Eligible</th>
                  </tr>
                </thead>
                <tbody>
                  {policies.map(policy => (
                    <tr key={policy.category}>
                      <td>{policy.category}</td>
                      <td><span className="badge badge-gray">{policy.max_autonomy}</span></td>
                      <td>{policy.risk_threshold}</td>
                      <td>{policy.consecutive_unchanged} / 20</td>
                      <td>
                        {policy.max_autonomy === "auto_send_low_risk" && policy.consecutive_unchanged >= 20 ? (
                          <span className="badge badge-success">Yes</span>
                        ) : (
                          <span className="badge badge-gray">No</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      {draft && selectedEmail && (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="card-header">
            <div className="card-title">Draft Response (v{draft.version})</div>
            <div className="badge badge-info">{draft.status}</div>
          </div>
          <div className="card-body">
            <div className="form-group">
              <label className="form-label">To: {selectedEmail.sender}</label>
              <label className="form-label" style={{ marginTop: 8 }}>Subject: Re: {selectedEmail.subject}</label>
            </div>
            <div className="form-group">
              <textarea className="form-textarea" value={draft.body_text} readOnly rows={15} />
            </div>
            {draft.citations.length > 0 && (
              <div>
                <label className="form-label">Citations ({draft.citations.length})</label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {draft.citations.map((c, i) => (
                    <span key={i} className="badge badge-info" title={c.snippet}>
                      {c.doc_title}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}