/**
 * Customer Dashboard Page for SQMS.
 *
 * Implements Stage 9.5 Canteen Discovery:
 * - Displays personalized customer greeting.
 * - Displays count of active canteens retrieved from backend.
 * - Search filter for quick client-side filtering.
 * - Card grid showing active canteens (name, code, location, operational hours).
 * - Action buttons to navigate to Canteen Details & Counter Discovery.
 * - Handles loading, empty, and backend error states with retry capabilities.
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { canteenService } from '../../services/canteenService.js';

export default function CustomerHome() {
  const { user, token } = useAuth();

  const [canteens, setCanteens] = useState([]);
  const [totalCanteens, setTotalCanteens] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');

  const fetchCanteens = useCallback(async (signal) => {
    setIsLoading(true);
    setErrorMessage(null);

    try {
      const response = await canteenService.listCanteens({
        token,
        page: 1,
        size: 50,
        signal,
      });

      setCanteens(response.items || []);
      setTotalCanteens(response.total || 0);
    } catch (err) {
      if (err.name === 'AbortError') return;
      setErrorMessage(
        err.message || 'Failed to load canteens. Please verify the backend service is running.'
      );
    } finally {
      setIsLoading(false);
    }
  }, [token]);

  useEffect(() => {
    const abortController = new AbortController();
    fetchCanteens(abortController.signal);

    return () => {
      abortController.abort();
    };
  }, [fetchCanteens]);

  // Client-side filtering by name, code, or location
  const filteredCanteens = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return canteens;

    return canteens.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.code.toLowerCase().includes(q) ||
        (c.location && c.location.toLowerCase().includes(q))
    );
  }, [canteens, searchQuery]);

  // Format opening and closing times safely
  const formatHours = (opening, closing) => {
    if (!opening && !closing) return 'Daily Operations';
    const cleanOpen = opening ? opening.slice(0, 5) : 'Open';
    const cleanClose = closing ? closing.slice(0, 5) : 'Close';
    return `${cleanOpen} – ${cleanClose}`;
  };

  return (
    <div className="portal-content">
      {/* Header Banner */}
      <div className="portal-content-header">
        <div className="discovery-toolbar">
          <div>
            <h2 className="portal-content-title">
              Welcome back, {user?.full_name || 'Customer'}!
            </h2>
            <p className="portal-content-subtitle">
              Browse available campus canteens to explore live counters, operational sessions, and real-time queue tokens.
            </p>
          </div>
          <div className="status-pill connected">
            {totalCanteens} {totalCanteens === 1 ? 'Canteen Available' : 'Canteens Available'}
          </div>
        </div>
      </div>

      {/* Discovery Section Controls */}
      <div className="discovery-toolbar">
        <h3 className="section-title">Campus Canteens</h3>
        <div className="search-input-wrapper">
          <span className="search-icon">🔍</span>
          <input
            type="text"
            className="search-input"
            placeholder="Search canteens by name, code, or location..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading available canteens from backend...</p>
        </div>
      )}

      {/* Error State with Retry */}
      {!isLoading && errorMessage && (
        <div className="state-container">
          <span className="state-icon">⚠️</span>
          <h4 className="state-title">Unable to Load Canteens</h4>
          <p className="state-desc">{errorMessage}</p>
          <button
            onClick={() => fetchCanteens()}
            className="btn btn-primary btn-sm"
          >
            Retry Connection
          </button>
        </div>
      )}

      {/* Empty State */}
      {!isLoading && !errorMessage && canteens.length === 0 && (
        <div className="state-container">
          <span className="state-icon">🍽️</span>
          <h4 className="state-title">No Active Canteens Found</h4>
          <p className="state-desc">
            There are currently no active canteens open for service. Please check back during scheduled operating hours.
          </p>
          <button
            onClick={() => fetchCanteens()}
            className="btn btn-outline btn-sm"
          >
            Refresh List
          </button>
        </div>
      )}

      {/* No Search Matches */}
      {!isLoading && !errorMessage && canteens.length > 0 && filteredCanteens.length === 0 && (
        <div className="state-container">
          <span className="state-icon">🔎</span>
          <h4 className="state-title">No Matching Canteens</h4>
          <p className="state-desc">
            No canteens matched your search query &ldquo;{searchQuery}&rdquo;.
          </p>
          <button
            onClick={() => setSearchQuery('')}
            className="btn btn-subtle btn-sm"
          >
            Clear Search Filter
          </button>
        </div>
      )}

      {/* Canteen Grid */}
      {!isLoading && !errorMessage && filteredCanteens.length > 0 && (
        <div className="canteen-grid">
          {filteredCanteens.map((canteen) => (
            <div key={canteen.id} className="canteen-card">
              <div className="canteen-card-top">
                <div className="canteen-header-row">
                  <h4 className="canteen-name">{canteen.name}</h4>
                  <span className="canteen-code-pill">{canteen.code}</span>
                </div>

                <div className="canteen-meta-list">
                  <div className="canteen-meta-item">
                    <span className="canteen-meta-icon">📍</span>
                    <span>{canteen.location || 'Campus Location'}</span>
                  </div>
                  <div className="canteen-meta-item">
                    <span className="canteen-meta-icon">🕒</span>
                    <span>{formatHours(canteen.opening_time, canteen.closing_time)}</span>
                  </div>
                </div>
              </div>

              <div className="canteen-card-footer">
                <span className="status-pill healthy">Open for Service</span>
                <Link
                  to={`/customer/canteens/${canteen.id}`}
                  className="btn btn-primary btn-sm"
                >
                  View Counters &rarr;
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
