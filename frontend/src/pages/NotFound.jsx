import React from 'react';
import { Link } from 'react-router-dom';

export default function NotFound() {
  return (
    <div className="not-found-page">
      <div className="not-found-card">
        <span className="not-found-code">404</span>
        <h2 className="not-found-title">Page Not Found</h2>
        <p className="not-found-description">
          The requested URL does not match any route in the Smart Queue Management System.
        </p>
        <Link to="/" className="btn btn-primary">
          &larr; Return to Home
        </Link>
      </div>
    </div>
  );
}
