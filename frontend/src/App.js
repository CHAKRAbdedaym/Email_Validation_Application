import React, { useState, useEffect, useRef } from "react";
import Papa from "papaparse";
import { Upload, Zap, CheckCircle, Settings, Download, FileText, Mail, Shield } from "lucide-react";

function App() {
  const [file, setFile] = useState(null);
  const [columns, setColumns] = useState([]);
  const [emailColumn, setEmailColumn] = useState("");
  const [exportColumns, setExportColumns] = useState(new Set());

  const [validationType, setValidationType] = useState("");
  
  const [smtpPrefix, setSmtpPrefix] = useState("");
  const [smtpParallelCount, setSmtpParallelCount] = useState("20");
  
  const [proxyHost, setProxyHost] = useState("");
  const [proxyPort, setProxyPort] = useState("");
  const [proxyUser, setProxyUser] = useState("");
  const [proxyPass, setProxyPass] = useState("");

  const [progress, setProgress] = useState(0);
  const [processing, setProcessing] = useState(false);
  const [downloadLinks, setDownloadLinks] = useState([]);
  const [dragOver, setDragOver] = useState(false);
  const progressIntervalRef = useRef(null);

  const handleFileChange = (e) => {
    const f = e.target.files[0];
    if (!f) return;
    if (f.type !== "text/csv" && !f.name.endsWith(".csv")) {
      alert("Please select a CSV file.");
      return;
    }
    setFile(f);
    Papa.parse(f, {
      preview: 1,
      header: true,
      skipEmptyLines: true,
      complete: (results) => {
        if (results.meta.fields && results.meta.fields.length > 0) {
          setColumns(results.meta.fields);
          setEmailColumn(results.meta.fields[0] || "");
          setExportColumns(new Set(results.meta.fields));
        } else {
          alert("Unable to detect columns from the CSV file.");
          setColumns([]);
          setEmailColumn("");
          setExportColumns(new Set());
        }
      },
      error: () => {
        alert("Error reading the CSV file.");
        setColumns([]);
        setEmailColumn("");
        setExportColumns(new Set());
      },
    });
  };

  const toggleExportColumn = (col) => {
    setExportColumns((prev) => {
      const newSet = new Set(prev);
      if (newSet.has(col)) newSet.delete(col);
      else newSet.add(col);
      return newSet;
    });
  };

  const handleSubmit = async () => {
    if (!file) return alert("Select a CSV file.");
    if (!validationType) return alert("Please select a validation method.");
    if (!emailColumn) return alert("Please select the column containing emails.");

    if (!exportColumns.has(emailColumn)) {
      setExportColumns((prev) => new Set(prev).add(emailColumn));
    }

    if (exportColumns.size === 0) return alert("Select at least one column to export.");

    let parallelCount = Number(smtpParallelCount);
    if (isNaN(parallelCount) || parallelCount < 1) parallelCount = 1;

    setProcessing(true);
    setProgress(0);
    setDownloadLinks([]);
    startProgressPolling();

    const formData = new FormData();
    formData.append("file", file);
    formData.append("validation_type", validationType);
    formData.append("email_column", emailColumn);
    formData.append("export_columns", JSON.stringify(Array.from(exportColumns)));
    formData.append("smtp_prefix", smtpPrefix);
    formData.append("smtp_parallel_count", parallelCount.toString());
    formData.append("proxy_host", proxyHost);
    formData.append("proxy_port", proxyPort);
    formData.append("proxy_user", proxyUser);
    formData.append("proxy_pass", proxyPass);

    try {
      const res = await fetch("http://127.0.0.1:8000/upload/", {
        method: "POST",
        body: formData,
      });

      if (!res.ok) throw new Error("Server error");

      const data = await res.json();
      clearInterval(progressIntervalRef.current);
      setProgress(100);
      setProcessing(false);
      
      // Set all files returned from backend
      setDownloadLinks(data.files);
    } catch (err) {
      clearInterval(progressIntervalRef.current);
      setProcessing(false);
      alert("Error: " + err.message);
    }
  };

  const startProgressPolling = () => {
    progressIntervalRef.current = setInterval(async () => {
      try {
        const res = await fetch("http://127.0.0.1:8000/progress/");
        if (!res.ok) throw new Error("Backend progress retrieval error");
        const data = await res.json();
        setProgress(data.progress);

        if (data.progress >= 100) {
          clearInterval(progressIntervalRef.current);
          setProcessing(false);
        }
      } catch (err) {
        clearInterval(progressIntervalRef.current);
        setProcessing(false);
        alert("Progress error: " + err.message);
      }
    }, 500);
  };

  const handleSaveClick = async (filename, type = 'all') => {
    try {
      const endpoint = type === 'all' 
        ? `http://127.0.0.1:8000/download/${filename}`
        : `http://127.0.0.1:8000/download/${type}/${filename}`;
      
      const response = await fetch(endpoint);
      if (!response.ok) throw new Error("Download failed");

      const blob = await response.blob();
      const downloadFilename = type === 'all' 
        ? filename 
        : `${type}_${filename}`;

      const handle = await window.showSaveFilePicker({
        suggestedName: downloadFilename,
        types: [
          {
            description: "CSV Files",
            accept: { "text/csv": [".csv"] },
          },
        ],
      });

      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();

      alert(`File ${downloadFilename} saved.`);
    } catch (err) {
      alert("Error: " + err.message);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    setDragOver(true);
  };
  const handleDragLeave = (e) => {
    e.preventDefault();
    setDragOver(false);
  };
  const handleDrop = (e) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files.length > 0) {
      const f = e.dataTransfer.files[0];
      if (f.type === "text/csv" || f.name.endsWith(".csv")) {
        setFile(f);
        Papa.parse(f, {
          preview: 1,
          header: true,
          skipEmptyLines: true,
          complete: (results) => {
            if (results.meta.fields && results.meta.fields.length > 0) {
              setColumns(results.meta.fields);
              setEmailColumn(results.meta.fields[0] || "");
              setExportColumns(new Set(results.meta.fields));
            } else {
              alert("Unable to detect columns from the CSV file.");
              setColumns([]);
              setEmailColumn("");
              setExportColumns(new Set());
            }
          },
          error: () => {
            alert("Error reading the CSV file.");
            setColumns([]);
            setEmailColumn("");
            setExportColumns(new Set());
          },
        });
      } else {
        alert("Please drop a CSV file.");
      }
    }
  };

  useEffect(() => {
    return () => {
      if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
    };
  }, []);

  const validationOptions = [
    { 
      key: "syntaxOnly", 
      label: "Syntax Verification", 
      description: "Basic email format verification",
      icon: <FileText className="w-5 h-5" />
    },
    { 
      key: "syntaxAndMx", 
      label: "Syntax + DNS Verification", 
      description: "Format verification with domain validation",
      icon: <Shield className="w-5 h-5" />
    },
    { 
      key: "smtpCheck", 
      label: "Syntax + DNS + SMTP Verification", 
      description: "Complete deliverability validation",
      icon: <Mail className="w-5 h-5" />
    },
    { 
      key: "syntaxAndSmtpNoDns", 
      label: "Syntax + SMTP (NO DNS Check)", 
      description: "Format and SMTP validation without DNS lookup",
      icon: <Mail className="w-5 h-5" />
    },
  ];

  return (
    <div className="min-h-screen bg-gradient-to-br from-gray-900 via-blue-900 to-purple-900 relative overflow-hidden">
      {/* Background Effects */}
      <div className="absolute inset-0 opacity-30">
        <div className="absolute top-20 left-20 w-96 h-96 bg-blue-500 rounded-full mix-blend-multiply filter blur-2xl animate-pulse"></div>
        <div className="absolute top-40 right-20 w-96 h-96 bg-purple-500 rounded-full mix-blend-multiply filter blur-2xl animate-pulse animation-delay-2000"></div>
        <div className="absolute -bottom-8 left-40 w-96 h-96 bg-indigo-500 rounded-full mix-blend-multiply filter blur-2xl animate-pulse animation-delay-4000"></div>
        <div className="absolute top-1/2 left-1/2 transform -translate-x-1/2 -translate-y-1/2 w-72 h-72 bg-cyan-500 rounded-full mix-blend-multiply filter blur-2xl animate-pulse animation-delay-6000"></div>
      </div>

      {/* Grid Pattern Overlay */}
      <div className="absolute inset-0 opacity-10">
        <div className="absolute inset-0" style={{
          backgroundImage: 'radial-gradient(circle at 1px 1px, rgba(255,255,255,0.3) 1px, transparent 0)',
          backgroundSize: '40px 40px'
        }}></div>
      </div>

      <div className="relative z-10 container mx-auto px-6 py-8 max-w-6xl">
        {/* Header */}
        <div className="text-center mb-16">
          <div className="flex items-center justify-center mb-8">
            <div className="relative">
              <div className="absolute inset-0 bg-gradient-to-r from-blue-600 to-purple-600 rounded-3xl blur-lg opacity-75"></div>
              <div className="relative p-6 bg-gradient-to-r from-blue-600 to-purple-600 rounded-3xl shadow-2xl">
                <Zap className="w-16 h-16 text-white" />
              </div>
            </div>
          </div>
          <h1 className="text-7xl font-black bg-gradient-to-r from-white via-blue-100 to-purple-100 bg-clip-text text-transparent mb-6 tracking-tight">
            Email Validator
          </h1>
          <div className="text-2xl font-bold bg-gradient-to-r from-blue-400 to-purple-400 bg-clip-text text-transparent mb-4">
            Professional Edition
          </div>
          <p className="text-xl text-gray-300 max-w-3xl mx-auto leading-relaxed">
            Enterprise-grade email validation with advanced SMTP verification and comprehensive reporting
          </p>
        </div>

        <div className="grid grid-cols-1 xl:grid-cols-1 gap-8">
          {/* Left Column - Configuration */}
          <div className="space-y-8">
            {/* File Upload Card */}
            <div className="bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
              <div className="flex items-center mb-6">
                <Upload className="w-6 h-6 text-blue-400 mr-3" />
                <h2 className="text-2xl font-bold text-white">Data Source</h2>
              </div>
              <div
                className={`border-2 border-dashed rounded-2xl p-8 text-center transition-all duration-300 relative cursor-pointer group ${
                  dragOver
                    ? "border-blue-400 bg-blue-500/20 scale-105"
                    : file
                    ? "border-emerald-400 bg-emerald-500/20"
                    : "border-gray-400 hover:border-blue-400 hover:bg-blue-500/10"
                }`}
                onDragOver={handleDragOver}
                onDragLeave={handleDragLeave}
                onDrop={handleDrop}
              >
                <div className="flex flex-col items-center">
                  <div className={`p-4 rounded-full mb-4 transition-all duration-300 ${
                    file ? "bg-emerald-500/20" : "bg-gray-500/20 group-hover:bg-blue-500/20"
                  }`}>
                    <Upload className={`w-12 h-12 ${file ? "text-emerald-400" : "text-gray-400 group-hover:text-blue-400"}`} />
                  </div>
                  {file ? (
                    <div className="space-y-2">
                      <p className="text-emerald-400 font-semibold text-lg">{file.name}</p>
                      <div className="flex items-center justify-center">
                        <CheckCircle className="w-5 h-5 text-emerald-400 mr-2" />
                        <span className="text-gray-300">File ready for processing</span>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-2">
                      <p className="text-white text-xl font-semibold">Drop your CSV file here</p>
                      <p className="text-gray-400">or click to browse your files</p>
                      <p className="text-xs text-gray-500">Supports CSV files up to 100MB</p>
                    </div>
                  )}
                </div>
                <input
                  type="file"
                  accept=".csv"
                  onChange={handleFileChange}
                  disabled={processing}
                  className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
                />
              </div>
            </div>

            {/* Validation Type Card */}
            <div className="bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
              <div className="flex items-center mb-6">
                <Settings className="w-6 h-6 text-purple-400 mr-3" />
                <h2 className="text-2xl font-bold text-white">Validation Method</h2>
              </div>
              <div className="space-y-4">
                {validationOptions.map(({ key, label, description, icon }) => (
                  <div
                    key={key}
                    className={`relative p-6 rounded-2xl border-2 transition-all duration-300 cursor-pointer group ${
                      validationType === key
                        ? "border-emerald-400 bg-emerald-500/20 shadow-lg shadow-emerald-500/30"
                        : "border-white/20 bg-white/5 hover:border-white/30 hover:bg-white/10"
                    }`}
                    onClick={() => !processing && setValidationType(key)}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-start space-x-4">
                        <div className={`p-3 rounded-xl ${
                          validationType === key ? "bg-emerald-500/30" : "bg-white/10"
                        }`}>
                          {icon}
                        </div>
                        <div className="flex-1">
                          <h3 className="text-white font-semibold text-lg mb-1">{label}</h3>
                          <p className="text-gray-400 text-sm">{description}</p>
                        </div>
                      </div>
                      <div className="relative">
                        <div
                          className={`w-12 h-6 rounded-full transition-all duration-300 ${
                            validationType === key ? "bg-emerald-500" : "bg-gray-600"
                          }`}
                        >
                          <div
                            className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white transition-all duration-300 transform ${
                              validationType === key ? "translate-x-6" : "translate-x-0"
                            }`}
                          />
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Right Column - Configuration Details */}
          <div className="space-y-8">
            {/* Column Selection Cards */}
            {columns.length > 0 && (
              <>
                {/* Email Column Selection */}
                <div className="bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
                  <div className="flex items-center mb-6">
                    <Mail className="w-6 h-6 text-cyan-400 mr-3" />
                    <h2 className="text-2xl font-bold text-white">Email Column</h2>
                  </div>
                  <div className="relative">
                    <select
                      value={emailColumn}
                      onChange={(e) => setEmailColumn(e.target.value)}
                      disabled={processing}
                      className="w-full appearance-none bg-white/5 border-2 border-white/20 rounded-xl px-6 py-4 text-white text-lg font-medium focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/50 transition-all duration-200"
                    >
                      {columns.map((col) => (
                        <option key={col} value={col} className="bg-gray-800 text-white">
                          {col}
                        </option>
                      ))}
                    </select>
                    <div className="absolute inset-y-0 right-4 flex items-center pointer-events-none">
                      <svg className="w-5 h-5 text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                      </svg>
                    </div>
                  </div>
                </div>

                {/* Export Columns Selection */}
                <div className="bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
                  <div className="flex items-center mb-6">
                    <Download className="w-6 h-6 text-orange-400 mr-3" />
                    <h2 className="text-2xl font-bold text-white">Export Columns</h2>
                  </div>
                  <div className="max-h-80 overflow-y-auto pr-2 space-y-3">
                    {columns.map((col) => (
                      <label
                        key={col}
                        className="flex items-center p-4 rounded-xl bg-white/5 hover:bg-white/10 transition-all duration-200 cursor-pointer group"
                      >
                        <div className="relative">
                          <input
                            type="checkbox"
                            checked={exportColumns.has(col)}
                            onChange={() => toggleExportColumn(col)}
                            disabled={processing}
                            className="sr-only"
                          />
                          <div className={`w-6 h-6 rounded-lg border-2 flex items-center justify-center transition-all duration-200 ${
                            exportColumns.has(col)
                              ? "bg-emerald-500 border-emerald-500"
                              : "border-white/30 group-hover:border-white/50"
                          }`}>
                            {exportColumns.has(col) && (
                              <CheckCircle className="w-4 h-4 text-white" />
                            )}
                          </div>
                        </div>
                        <span className="ml-4 text-white font-medium">{col}</span>
                      </label>
                    ))}
                  </div>
                </div>
              </>
            )}

            {/* SMTP Advanced Options */}
            {(validationType === "smtpCheck" || validationType === "syntaxAndSmtpNoDns") && (
              <div className="bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
                <div className="flex items-center mb-6">
                  <Shield className="w-6 h-6 text-red-400 mr-3" />
                  <h2 className="text-2xl font-bold text-white">Advanced SMTP Options</h2>
                </div>

                <div className="space-y-6">
                  <div>
                    <label className="block text-white font-semibold mb-3">Catch-all Detection Prefix</label>
                    <input
                      type="text"
                      value={smtpPrefix}
                      onChange={(e) => setSmtpPrefix(e.target.value.trim())}
                      disabled={processing}
                      placeholder="e.g., XSZDZ123"
                      className="w-full bg-white/5 border-2 border-white/20 rounded-xl px-6 py-4 text-white focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-400/50 transition-all duration-200"
                    />
                  </div>

                  <div>
                    <label className="block text-white font-semibold mb-3">Parallel Connections</label>
                    <input
                      type="number"
                      value={smtpParallelCount}
                      onChange={(e) => setSmtpParallelCount(e.target.value)}
                      disabled={processing}
                      className="w-full bg-white/5 border-2 border-white/20 rounded-xl px-6 py-4 text-white focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-400/50 transition-all duration-200"
                    />
                  </div>

                  <div>
                    <label className="block text-white font-semibold mb-4">Proxy Configuration</label>
                    <div className="grid grid-cols-2 gap-4">
                      <input
                        type="text"
                        value={proxyHost}
                        onChange={(e) => setProxyHost(e.target.value.trim())}
                        disabled={processing}
                        placeholder="Proxy Host"
                        className="bg-white/5 border-2 border-white/20 rounded-xl px-4 py-3 text-white focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-400/50 transition-all duration-200"
                      />
                      <input
                        type="text"
                        value={proxyPort}
                        onChange={(e) => setProxyPort(e.target.value.trim())}
                        disabled={processing}
                        placeholder="Port"
                        className="bg-white/5 border-2 border-white/20 rounded-xl px-4 py-3 text-white focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-400/50 transition-all duration-200"
                      />
                      <input
                        type="text"
                        value={proxyUser}
                        onChange={(e) => setProxyUser(e.target.value.trim())}
                        disabled={processing}
                        placeholder="Username"
                        className="bg-white/5 border-2 border-white/20 rounded-xl px-4 py-3 text-white focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-400/50 transition-all duration-200"
                      />
                      <input
                        type="password"
                        value={proxyPass}
                        onChange={(e) => setProxyPass(e.target.value)}
                        disabled={processing}
                        placeholder="Password"
                        className="bg-white/5 border-2 border-white/20 rounded-xl px-4 py-3 text-white focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-400/50 transition-all duration-200"
                      />
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Action Button */}
        <div className="flex justify-center mt-12">
          <button
            onClick={handleSubmit}
            disabled={processing || !validationType || !file}
            className={`relative px-16 py-6 rounded-2xl font-bold text-xl transition-all duration-300 ${
              processing || !validationType || !file
                ? "bg-gray-600 cursor-not-allowed opacity-50"
                : "bg-gradient-to-r from-blue-600 to-purple-600 hover:from-blue-700 hover:to-purple-700 transform hover:scale-105 shadow-2xl hover:shadow-blue-500/50"
            } text-white overflow-hidden`}
          >
            {!processing && (
              <div className="absolute inset-0 bg-gradient-to-r from-blue-400 to-purple-400 opacity-0 hover:opacity-20 transition-opacity duration-300"></div>
            )}
            <div className="relative flex items-center">
              {processing ? (
                <>
                  <div className="w-7 h-7 border-3 border-white border-t-transparent rounded-full animate-spin mr-4"></div>
                  Processing Validation...
                </>
              ) : (
                <>
                  <Zap className="w-7 h-7 mr-4" />
                  Start Validation
                </>
              )}
            </div>
          </button>
        </div>

        {/* Progress Section */}
        {processing && (
          <div className="mt-12 bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
            <div className="text-center mb-8">
              <div className="inline-flex items-center justify-center w-16 h-16 bg-gradient-to-r from-blue-500 to-purple-500 rounded-full mb-4">
                <div className="w-8 h-8 border-3 border-white border-t-transparent rounded-full animate-spin"></div>
              </div>
              <h3 className="text-2xl font-bold text-white mb-2">Processing Your Data</h3>
              <p className="text-gray-400">Advanced validation algorithms are analyzing your email list</p>
            </div>
            
            <div className="relative">
              <div className="bg-gray-700/50 rounded-2xl h-4 overflow-hidden shadow-inner">
                <div
                  className="h-full bg-gradient-to-r from-blue-500 via-purple-500 to-blue-500 transition-all duration-500 ease-out relative overflow-hidden"
                  style={{ width: `${progress}%` }}
                >
                  <div className="absolute inset-0 bg-white/30 animate-pulse"></div>
                  <div className="absolute inset-0 bg-gradient-to-r from-transparent via-white/20 to-transparent animate-pulse"></div>
                </div>
              </div>
              <div className="flex justify-between mt-4">
                <span className="text-gray-400">Progress</span>
                <span className="text-white font-bold text-lg">{progress}%</span>
              </div>
            </div>
          </div>
        )}

        {/* Results Section */}
        {downloadLinks.length > 0 && (
          <div className="mt-12 bg-white/10 backdrop-blur-xl rounded-3xl p-8 border border-white/20 shadow-2xl">
            <div className="flex items-center mb-8">
              <div className="p-3 bg-emerald-500/20 rounded-xl mr-4">
                <CheckCircle className="w-8 h-8 text-emerald-400" />
              </div>
              <div>
                <h3 className="text-3xl font-bold text-white">Validation Complete</h3>
                <p className="text-gray-400">Your processed files are ready for download</p>
              </div>
            </div>
            
            <div className="grid grid-cols-1 gap-6">
              {downloadLinks.map((filename) => {
                // Determine file type based on filename
                let fileType = "Valid And Invalid results";
                let buttonColor = "from-blue-500 to-indigo-500";
                let buttonHover = "from-blue-600 to-indigo-600";
                let buttonShadow = "hover:shadow-blue-500/30";
                let icon = <Download className="w-5 h-5 mr-2" />;
                
                if (filename.includes("_valid.")) {
                  fileType = "Valid Only";
                  buttonColor = "from-emerald-500 to-green-500";
                  buttonHover = "from-emerald-600 to-green-600";
                  buttonShadow = "hover:shadow-emerald-500/30";
                  icon = <CheckCircle className="w-5 h-5 mr-2" />;
                } else if (filename.includes("_invalid.")) {
                  fileType = "Invalid Only";
                  buttonColor = "from-red-500 to-rose-500";
                  buttonHover = "from-red-600 to-rose-600";
                  buttonShadow = "hover:shadow-red-500/30";
                  icon = <Shield className="w-5 h-5 mr-2" />;
                }

                return (
                  <div
                    key={filename}
                    className="group bg-white/5 hover:bg-white/10 border border-white/10 hover:border-white/20 rounded-2xl p-6 transition-all duration-300 hover:shadow-lg"
                  >
                    <div className="flex flex-col space-y-4">
                      <div className="flex items-center space-x-4">
                        <div className="p-3 bg-blue-500/20 rounded-xl">
                          <FileText className="w-6 h-6 text-blue-400" />
                        </div>
                        <div>
                          <h4 className="text-white font-semibold text-lg">{filename}</h4>
                          <p className="text-gray-400 text-sm">Download {fileType} results</p>
                        </div>
                      </div>
                      
                      <button
                        onClick={() => handleSaveClick(filename, 'all')}
                        className={`px-4 py-3 bg-gradient-to-r ${buttonColor} hover:${buttonHover} rounded-xl text-white font-semibold transition-all duration-300 transform hover:scale-[1.02] shadow-lg ${buttonShadow} flex items-center justify-center`}
                      >
                        {icon}
                        Download {fileType}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default App;