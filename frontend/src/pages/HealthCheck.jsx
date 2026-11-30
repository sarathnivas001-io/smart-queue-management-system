import React, { useState, useEffect, useCallback } from 'react';
import { checkAppHealth, checkDbHealth } from '../services/healthService.js';
import { config } from '../services/config.js';

export default function HealthCheck() {
  const [appStatus, setAppStatus] = useState({
    status: 'checking', // 'checking' | 'healthy' | 'error'
    data: null,
    error: null,
  });

  const [dbStatus, setDbStatus] = useState({
    status: 'checking', // 'checking' | 'connected' | 'error'
    data: null,
    error: null,
  });

  const [lastChecked, setLastChecked] = useState(null);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const performHealthChecks = useCallback(async (abortSignal) => {
    setIsRefreshing(true);
    setAppStatus({ status: 'checking', data: null, error: null });
    setDbStatus({ status: 'checking', data: null, error: null });

    // 1. Check Application Health
    try {
      const appResult = await checkAppHealth({ signal: abortSignal });
      setAppStatus({
        status: 'healthy',
        data: appResult,
        error: null,
      });
    } catch (err) {
      if (err.name !== 'AbortError') {
        setAppStatus({
          status: 'error',
          data: err.data || null,
          error: err.message || 'Application health check failed',
        });
      }
    }

    // 2. Check Database Health
    try {
      const dbResult = await checkDbHealth({ signal: abortSignal });
      setDbStatus({
        status: dbResult?.database === 'connected' ? 'connected' : 'healthy',
        data: dbResult,
        error: null,
      });
    } catch (err) {
      if (err.name !== 'AbortError') {
        setDbStatus({
          status: 'error',
          data: err.data || null,
          error: err.message || 'Database health check failed',
        });
      }
    }

    setIsRefreshing(false);
    setLastChecked(new Date().toLocaleTimeString());
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    performHealthChecks(controller.signal);

    return () => {
      controller.abort();
    };
  }, [performHealthChecks]);

  return (
    <div className="health-check-section">
      <div className="health-header">
        <div>
          <h2 className="health-title">Backend Integration & Diagnostics</h2>
          <p className="health-subtitle">
            Live HTTP health diagnostics between React frontend and FastAPI backend.
          </p>
        </div>
        <button
          className="refresh-button"
          onClick={() => performHealthChecks()}
          disabled={isRefreshing}
          aria-label="Re-run Health Checks"
        >
          {isRefreshing ? 'Checking...' : '↻ Re-run Checks'}
        </button>
      </div>

      <div className="health-cards-grid">
        {/* Backend API Health Card */}
        <div className={`health-card ${appStatus.status}`}>
          <div className="health-card-header">
            <span className="health-card-icon">⚡</span>
            <div className="health-card-info">
              <h3 className="health-card-title">Backend API Service</h3>
              <p className="health-card-endpoint">{config.backendBaseUrl}/health</p>
            </div>
            <span className={`status-pill ${appStatus.status}`}>
              {appStatus.status === 'checking' && 'Checking...'}
              {appStatus.status === 'healthy' && 'Healthy (200 OK)'}
              {appStatus.status === 'error' && 'Unavailable'}
            </span>
          </div>

          <div className="health-card-body">
            {appStatus.status === 'checking' && (
              <p className="status-text muted">Querying backend service...</p>
            )}
            {appStatus.status === 'healthy' && (
              <div className="response-box success">
                <span className="response-label">Response payload:</span>
                <code>{JSON.stringify(appStatus.data)}</code>
              </div>
            )}
            {appStatus.status === 'error' && (
              <div className="response-box error">
                <span className="response-label">Diagnostics error:</span>
                <code>{appStatus.error}</code>
              </div>
            )}
          </div>
        </div>

        {/* Database Health Card */}
        <div className={`health-card ${dbStatus.status}`}>
          <div className="health-card-header">
            <span className="health-card-icon">🗄️</span>
            <div className="health-card-info">
              <h3 className="health-card-title">PostgreSQL Database</h3>
              <p className="health-card-endpoint">{config.backendBaseUrl}/health/db</p>
            </div>
            <span className={`status-pill ${dbStatus.status}`}>
              {dbStatus.status === 'checking' && 'Checking...'}
              {dbStatus.status === 'connected' && 'Connected (200 OK)'}
              {dbStatus.status === 'error' && 'Disconnected'}
            </span>
          </div>

          <div className="health-card-body">
            {dbStatus.status === 'checking' && (
              <p className="status-text muted">Verifying PostgreSQL connectivity via SQLAlchemy...</p>
            )}
            {dbStatus.status === 'connected' && (
              <div className="response-box success">
                <span className="response-label">Response payload:</span>
                <code>{JSON.stringify(dbStatus.data)}</code>
              </div>
            )}
            {dbStatus.status === 'error' && (
              <div className="response-box error">
                <span className="response-label">Diagnostics error:</span>
                <code>{dbStatus.error}</code>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="health-meta">
        <span>Target API Prefix: <code>{config.apiBaseUrl}</code></span>
        {lastChecked && <span>Last Checked: {lastChecked}</span>}
      </div>
    </div>
  );
}
