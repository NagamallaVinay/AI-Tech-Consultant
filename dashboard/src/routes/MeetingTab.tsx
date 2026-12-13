import { useState, useEffect } from "react";
import axios from "axios";

const MI_API = "/api/mi";

interface Meeting {
  id: string;
  title: string;
  status: string;
  participants: string[];
  duration_seconds: number | null;
  created_at: string;
}

interface Requirement {
  id: string;
  meeting_id: string;
  version: number;
  requirement: string;
  category: string;
  priority: string;
  verified: boolean;
}

interface Proposal {
  id: string;
  meeting_id: string;
  version: number;
  status: string;
  created_at: string;
}

export default function MeetingTab() {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [selectedMeeting, setSelectedMeeting] = useState<Meeting | null>(null);
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [loading, setLoading] = useState(false);
  const [newMeetingTitle, setNewMeetingTitle] = useState("");
  const [transcriptText, setTranscriptText] = useState("");

  useEffect(() => {
    loadMeetings();
  }, []);

  async function loadMeetings() {
    try {
      const res = await axios.get(`${MI_API}/api/v1/meetings`);
      setMeetings(res.data);
    } catch (e) {
      console.error("Failed to load meetings", e);
    }
  }

  async function createMeeting() {
    if (!newMeetingTitle.trim()) return;
    setLoading(true);
    try {
      const formData = new FormData();
      formData.append("title", newMeetingTitle);
      if (transcriptText.trim()) {
        const blob = new Blob([transcriptText], { type: "text/plain" });
        formData.append("transcript", blob, "transcript.txt");
      }
      const res = await axios.post(`${MI_API}/api/v1/meetings`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setNewMeetingTitle("");
      setTranscriptText("");
      loadMeetings();
      setSelectedMeeting(res.data);
    } catch (e) {
      console.error("Failed to create meeting", e);
      alert("Failed to create meeting");
    } finally {
      setLoading(false);
    }
  }

  async function loadMeetingDetails(meetingId: string) {
    try {
      const [reqRes, propRes] = await Promise.all([
        axios.get(`${MI_API}/api/v1/meetings/${meetingId}/requirements`),
        axios.get(`${MI_API}/api/v1/meetings/${meetingId}/proposals`),
      ]);
      setRequirements(reqRes.data);
      setProposals(propRes.data);
    } catch (e) {
      console.error("Failed to load meeting details", e);
    }
  }

  async function handleSelectMeeting(meeting: Meeting) {
    setSelectedMeeting(meeting);
    await loadMeetingDetails(meeting.id);
  }

  async function generateProposal() {
    if (!selectedMeeting) return;
    setLoading(true);
    try {
      // Get cost summary first
      const costRes = await axios.get(`${MI_API}/api/v1/meetings/${selectedMeeting.id}/cost-summary`);
      const proposalRes = await axios.post(`${MI_API}/api/v1/meetings/${selectedMeeting.id}/proposal`, {
        scope_markdown: "# Scope\n\nGenerated from meeting requirements.",
        timeline_markdown: "# Timeline\n\n- Week 1-2: Requirements analysis\n- Week 3-4: Implementation\n- Week 5: Testing & deployment",
        cost_estimate: costRes.data,
      });
      setProposals([proposalRes.data, ...proposals]);
    } catch (e) {
      console.error("Failed to generate proposal", e);
      alert("Failed to generate proposal");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <h1 className="page-title">Meeting Intelligence</h1>

      <div className="grid grid-2" style={{ marginBottom: 24, gap: 16 }}>
        <div className="card">
          <div className="card-header"><div className="card-title">Create Meeting</div></div>
          <div className="card-body">
            <div className="form-group">
              <label className="form-label">Meeting Title</label>
              <input
                className="form-input"
                value={newMeetingTitle}
                onChange={e => setNewMeetingTitle(e.target.value)}
                placeholder="Enter meeting title"
              />
            </div>
            <div className="form-group">
              <label className="form-label">Transcript (optional)</label>
              <textarea
                className="form-textarea"
                value={transcriptText}
                onChange={e => setTranscriptText(e.target.value)}
                placeholder="Paste meeting transcript here..."
                rows={6}
              />
            </div>
            <button className="btn btn-primary" onClick={createMeeting} disabled={loading || !newMeetingTitle.trim()}>
              {loading ? "Creating..." : "Create Meeting"}
            </button>
          </div>
        </div>

        <div className="card">
          <div className="card-header"><div className="card-title">Meetings</div></div>
          <div className="card-body" style={{ padding: 0 }}>
            <div className="table-container">
              <table>
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Participants</th>
                    <th>Duration</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {meetings.map(meeting => (
                    <tr key={meeting.id} onClick={() => handleSelectMeeting(meeting)} style={{ cursor: "pointer" }}>
                      <td><strong>{meeting.title}</strong></td>
                      <td>{meeting.participants.slice(0, 3).join(", ")}{meeting.participants.length > 3 ? ` +${meeting.participants.length - 3}` : ""}</td>
                      <td>{meeting.duration_seconds ? `${Math.round(meeting.duration_seconds / 60)} min` : "-"}</td>
                      <td>
                        <span className={`badge ${meeting.status === "completed" ? "badge-success" : meeting.status === "processing" ? "badge-warning" : "badge-gray"}`}>
                          {meeting.status}
                        </span>
                      </td>
                      <td>
                        <button className="btn btn-secondary btn-sm" onClick={e => { e.stopPropagation(); handleSelectMeeting(meeting); }}>
                          View
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {meetings.length === 0 && (
              <div className="empty-state"><p>No meetings yet. Create one to get started.</p></div>
            )}
          </div>
        </div>
      </div>

      {selectedMeeting && (
        <div>
          <div className="card" style={{ marginBottom: 16 }}>
            <div className="card-header">
              <div className="card-title">{selectedMeeting.title}</div>
              <div style={{ display: "flex", gap: 8 }}>
                <span className="badge badge-info">v{requirements.length > 0 ? Math.max(...requirements.map(r => r.version)) : 1}</span>
                <button className="btn btn-primary btn-sm" onClick={generateProposal} disabled={loading || requirements.length === 0}>
                  Generate Proposal
                </button>
              </div>
            </div>
            <div className="card-body">
              <div className="grid grid-2" style={{ gap: 16 }}>
                <div>
                  <h4 style={{ marginBottom: 12 }}>Requirements ({requirements.length})</h4>
                  {requirements.length === 0 ? (
                    <p style={{ color: "var(--text-muted)" }}>No requirements extracted yet.</p>
                  ) : (
                    <div className="table-container">
                      <table>
                        <thead>
                          <tr><th>Requirement</th><th>Category</th><th>Priority</th><th>Verified</th></tr>
                        </thead>
                        <tbody>
                          {requirements.map(req => (
                            <tr key={req.id}>
                              <td style={{ maxWidth: 300 }}>{req.requirement}</td>
                              <td><span className="badge badge-gray">{req.category}</span></td>
                              <td><span className={`badge ${req.priority === "must" ? "badge-danger" : req.priority === "should" ? "badge-warning" : "badge-info"}`}>{req.priority}</span></td>
                              <td>{req.verified ? "✅" : "❌"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
                <div>
                  <h4 style={{ marginBottom: 12 }}>Proposals ({proposals.length})</h4>
                  {proposals.length === 0 ? (
                    <p style={{ color: "var(--text-muted)" }}>No proposals generated.</p>
                  ) : (
                    <div className="table-container">
                      <table>
                        <thead>
                          <tr><th>Version</th><th>Status</th><th>Actions</th></tr>
                        </thead>
                        <tbody>
                          {proposals.map(prop => (
                            <tr key={prop.id}>
                              <td>v{prop.version}</td>
                              <td>
                                <span className={`badge ${prop.status === "approved" ? "badge-success" : prop.status === "draft" ? "badge-gray" : "badge-danger"}`}>
                                  {prop.status}
                                </span>
                              </td>
                              <td>
                                {prop.status === "draft" && (
                                  <button className="btn btn-primary btn-sm" onClick={() => alert("Approve functionality not fully implemented")}>
                                    Approve
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}