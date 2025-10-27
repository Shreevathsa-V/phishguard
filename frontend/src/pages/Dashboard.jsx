import { useState, useEffect } from "react";
import { useOutletContext, useNavigate } from "react-router-dom";
import { AlertTriangle, Mail, Shield, Zap, RefreshCw } from "lucide-react";
import { motion } from "framer-motion";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

export default function Dashboard() {
  const { user, setUser } = useOutletContext();
  const navigate = useNavigate();

  const [text, setText] = useState("");
  const [qcScore, setQcScore] = useState(null);
  const [qcLabel, setQcLabel] = useState(null);
  const [emails, setEmails] = useState([]);
  const [stats, setStats] = useState({ scanned: 0, phishing: 0 });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user) navigate("/login");
    else {
      loadRecentEmails();
      loadOverallStats();
    }
  }, [user, navigate]);

  const getAuthHeaders = () => ({
    "Content-Type": "application/json",
    Authorization: `Bearer ${localStorage.getItem("access_token")}`,
  });

  const handleApiError = (res) => {
    if (res.status === 401) {
      localStorage.removeItem("access_token");
      setUser?.(null);
      navigate("/login");
      throw new Error("Session expired. Please log in again.");
    }
  };

  const loadOverallStats = async () => {
    try {
      const res = await fetch(`${API_BASE}/emails/stats`, { headers: getAuthHeaders() });
      if (res.ok) {
        const data = await res.json();
        setStats({
          scanned: data.total_scanned ?? 0,
          phishing: data.total_phishing ?? 0,
        });
      } else handleApiError(res);
    } catch (err) {
      console.error("Stats load failed:", err);
    }
  };

  const loadRecentEmails = async () => {
    try {
      const res = await fetch(`${API_BASE}/emails/latest?limit=20`, { headers: getAuthHeaders() });
      if (res.ok) {
        const data = await res.json();
        setEmails(Array.isArray(data) ? data : data.emails || data || []);
      } else handleApiError(res);
    } catch (err) {
      console.error("Emails load failed:", err);
      setError(err.message);
    }
  };

  const analyze = async (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/predict`, {
        method: "POST",
        headers: getAuthHeaders(),
        body: JSON.stringify({ text }),
      });
      if (res.ok) {
        const d = await res.json();
        setQcScore(+d.score);
        setQcLabel(+d.label);
      } else handleApiError(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const scanGmail = async () => {
    if (!user?.gmail_connected) return alert("Please connect your Gmail account first.");
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/emails/scan`, {
        method: "POST",
        headers: getAuthHeaders(),
        body: JSON.stringify({ max_messages: 20, query: "in:inbox" }),
      });
      if (res.ok) {
        const r = await res.json();
        await loadOverallStats();
        await loadRecentEmails();
        alert(`✅ Scan completed!\n📧 Scanned: ${r.scanned}\n🚨 Phishing detected: ${r.phishing_detected}`);
      } else handleApiError(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  if (!user) return null;

  return (
    <motion.div
      className="w-full max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-10 overflow-x-hidden"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      {/* Error Alert */}
      {error && (
        <div className="flex items-center bg-red-50 border-l-4 border-red-500 text-red-800 p-4 rounded-xl shadow-sm">
          <AlertTriangle className="h-5 w-5 mr-3" />
          <p className="flex-grow">{error}</p>
          <button
            onClick={() => setError("")}
            className="text-red-600 font-bold hover:text-red-800 transition"
          >
            ×
          </button>
        </div>
      )}

      {/* Stats Section */}
      <motion.section
        className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5"
        initial="hidden"
        animate="visible"
        variants={{
          hidden: {},
          visible: { transition: { staggerChildren: 0.15 } },
        }}
      >
        {[
          {
            title: "Emails Scanned (Total)",
            value: stats.scanned,
            color: "blue",
            icon: Mail,
          },
          {
            title: "Phishing Detected (Total)",
            value: stats.phishing,
            color: "red",
            icon: AlertTriangle,
          },
          {
            title: "Gmail Status",
            value: user.gmail_connected ? "Connected" : "Not Connected",
            color: user.gmail_connected ? "green" : "orange",
            icon: Shield,
          },
        ].map(({ title, value, color, icon: Icon }, i) => (
          <motion.div
            key={i}
            className={`bg-white/70 backdrop-blur-md rounded-2xl border border-gray-100 shadow-lg p-6 flex justify-between items-center hover:shadow-2xl hover:scale-[1.02] transition-all duration-200`}
            initial={{ opacity: 0, y: 15 }}
            animate={{ opacity: 1, y: 0 }}
          >
            <div>
              <p className="text-sm text-gray-500">{title}</p>
              <p
                className={`text-3xl sm:text-4xl font-extrabold mt-2 ${
                  color === "red"
                    ? "text-red-600"
                    : color === "blue"
                    ? "text-blue-600"
                    : color === "green"
                    ? "text-green-600"
                    : "text-orange-500"
                }`}
              >
                {value}
              </p>
            </div>
            <Icon className={`h-9 w-9 sm:h-10 sm:w-10 text-${color}-500 opacity-40`} />
          </motion.div>
        ))}
      </motion.section>

      {/* Quick Check Analyzer */}
      <motion.section
        className="bg-white/80 backdrop-blur-xl rounded-2xl border-t-4 border-blue-500 p-6 sm:p-8 shadow-lg"
        initial={{ opacity: 0, y: 25 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.1 }}
      >
        <h2 className="font-bold text-xl sm:text-2xl text-gray-800 mb-6 flex items-center">
          <Zap className="h-5 w-5 mr-2 text-blue-600" /> Quick Check Analyzer
        </h2>
        <form onSubmit={analyze} className="space-y-6">
          <textarea
            className="w-full border border-gray-300 rounded-xl p-4 h-40 sm:h-44 resize-none focus:ring-2 focus:ring-blue-500 bg-gray-50/60"
            placeholder="Paste any suspicious email text here..."
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="flex flex-col sm:flex-row items-center gap-4">
            <button
              type="submit"
              className="px-8 py-3 rounded-full bg-gradient-to-r from-blue-600 to-blue-700 text-white font-semibold hover:shadow-lg transition disabled:opacity-50 w-full sm:w-auto"
              disabled={loading || !text.trim()}
            >
              {loading ? "Analyzing..." : "Analyze Text"}
            </button>
            {qcScore !== null && (
              <motion.div
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                className={`flex items-center px-5 py-2 rounded-full text-sm font-semibold shadow-md ${
                  qcLabel
                    ? "bg-red-100 text-red-700 border border-red-300"
                    : "bg-green-100 text-green-700 border border-green-300"
                }`}
              >
                {qcLabel ? (
                  <AlertTriangle className="h-4 w-4 mr-2" />
                ) : (
                  <Shield className="h-4 w-4 mr-2" />
                )}
                {qcLabel ? "PHISHING RISK" : "SAFE"}
                <span className="ml-3 text-gray-600 font-normal">
                  Score: {qcScore.toFixed(4)}
                </span>
              </motion.div>
            )}
          </div>
        </form>
      </motion.section>

      {/* Gmail Scan History */}
      <motion.section
        className="bg-white/80 backdrop-blur-xl rounded-2xl border-t-4 border-green-500 p-6 sm:p-8 shadow-lg"
        initial={{ opacity: 0, y: 25 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.2 }}
      >
        <div className="flex flex-col sm:flex-row justify-between items-center mb-6 gap-3 sm:gap-0">
          <h2 className="font-bold text-xl sm:text-2xl text-gray-800 flex items-center text-center sm:text-left">
            <Mail className="h-5 w-5 mr-2 text-green-600" /> Recent Gmail Scan History
          </h2>
          <button
            onClick={scanGmail}
            className="flex items-center justify-center w-full sm:w-auto px-6 py-2 rounded-full bg-gradient-to-r from-green-600 to-green-700 text-white font-semibold hover:shadow-lg disabled:opacity-50"
            disabled={loading || !user.gmail_connected}
          >
            <RefreshCw className="h-4 w-4 mr-2" />
            {loading ? "Scanning..." : "Scan Gmail"}
          </button>
        </div>

        {emails.length ? (
          <div className="space-y-4">
            {emails.map((email, i) => (
              <motion.div
                key={i}
                className="border border-gray-200 rounded-xl p-5 bg-gray-50/70 flex flex-col sm:flex-row sm:justify-between gap-3 hover:shadow-md hover:border-green-200 transition-all duration-200"
                initial={{ opacity: 0, y: 15 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.03 }}
              >
                <div className="flex-1 pr-4 break-words">
                  <h3 className="font-semibold text-gray-900 sm:break-words">
                    {email.subject || "(No Subject)"}
                  </h3>
                  <p className="text-sm text-gray-600 mt-1">{email.sender}</p>
                  <p className="text-sm text-gray-500 mt-2 line-clamp-2 italic">
                    {email.snippet}
                  </p>
                  <p className="text-xs text-gray-400 mt-3">
                    Scanned: {new Date(email.created_at || Date.now()).toLocaleString()}
                  </p>
                </div>
                <div className="text-right flex flex-col items-end">
                  <div
                    className={`px-3 py-1 rounded-full text-xs font-bold shadow-sm ${
                      email.label === 1
                        ? "bg-red-500 text-white"
                        : "bg-green-500 text-white"
                    }`}
                  >
                    {email.label === 1 ? "PHISHING" : "SAFE"}
                  </div>
                  {email.score !== undefined && (
                    <div className="text-xs text-gray-500 mt-1 font-mono">
                      Score: {email.score.toFixed(4)}
                    </div>
                  )}
                </div>
              </motion.div>
            ))}
          </div>
        ) : (
          <div className="text-center py-12 text-gray-500 border-2 border-dashed border-gray-300 rounded-lg bg-gray-50/60">
            <div className="text-5xl mb-2">📭</div>
            <p className="font-semibold">No Scan History</p>
            <p className="text-sm mt-1">Connect Gmail and click “Scan Gmail”.</p>
          </div>
        )}
      </motion.section>
    </motion.div>
  );
}