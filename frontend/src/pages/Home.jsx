import React from 'react';
import { Link } from 'react-router-dom';

export default function Home() {
  const features = [
    {
      icon: '🎫',
      title: 'Real-Time Queue Management',
      description: 'Synchronized live order tracking and queue advancement powered by WebSocket broadcasting and Redis Pub/Sub.'
    },
    {
      icon: '🍽️',
      title: 'Multi-Canteen Operations',
      description: 'Support for multiple independent canteens, counters, and service sessions with strict staff and customer isolation.'
    },
    {
      icon: '⚡',
      title: 'High-Concurrency Tokens',
      description: 'Atomic token allocation and idempotent order creation engine backed by transactional PostgreSQL operations.'
    },
    {
      icon: '🔐',
      title: 'Role-Based Access Control',
      description: 'Scoped permission boundaries for Customers, Canteen Staff, Managers, and Super Administrators.'
    }
  ];

  const portals = [
    {
      title: 'Customer Portal',
      description: 'Browse menus, track order status, and view real-time serving tokens.',
      path: '/customer',
      badge: 'Customer'
    },
    {
      title: 'Staff Portal',
      description: 'Live counter queue control, ticket advance, and order preparation console.',
      path: '/staff',
      badge: 'Staff'
    },
    {
      title: 'Admin Portal',
      description: 'Canteen configuration, menu item pricing, and counter session assignments.',
      path: '/admin',
      badge: 'Admin'
    },
    {
      title: 'Super Admin Console',
      description: 'System-wide canteen audit, user roles, and platform health telemetry.',
      path: '/super-admin',
      badge: 'Global'
    }
  ];

  return (
    <div className="home-page">
      <section className="hero-section">
        <h1 className="hero-title">Smart Queue Management System</h1>
        <p className="hero-subtitle">
          High-performance distributed canteen ordering, synchronized queue advancement,
          and real-time counter token tracking.
        </p>
        <div className="hero-cta-group">
          <Link to="/login" className="btn btn-primary btn-lg">
            Sign In to Account
          </Link>
          <Link to="/register" className="btn btn-outline btn-lg">
            Register as Customer
          </Link>
          <Link to="/health" className="btn btn-subtle btn-lg">
            System Diagnostics
          </Link>
        </div>
      </section>

      {/* Role Navigation Shell Previews */}
      <section className="section-block">
        <div className="section-header">
          <h2 className="section-title">Application Portals</h2>
          <p className="section-subtitle">
            Explore the responsive application shells designed for each user role.
          </p>
        </div>
        <div className="portals-grid">
          {portals.map((portal, index) => (
            <Link key={index} to={portal.path} className="portal-card">
              <div className="portal-card-top">
                <span className="portal-card-badge">{portal.badge}</span>
                <span className="arrow-icon">&rarr;</span>
              </div>
              <h3 className="portal-card-title">{portal.title}</h3>
              <p className="portal-card-description">{portal.description}</p>
            </Link>
          ))}
        </div>
      </section>

      {/* System Features Grid */}
      <section className="section-block">
        <div className="section-header">
          <h2 className="section-title">Engineered Capabilities</h2>
          <p className="section-subtitle">
            Built upon resilient PostgreSQL concurrency and distributed Redis Pub/Sub event streams.
          </p>
        </div>
        <div className="cards-grid">
          {features.map((feature, index) => (
            <div key={index} className="card">
              <span className="card-icon">{feature.icon}</span>
              <h3 className="card-title">{feature.title}</h3>
              <p className="card-description">{feature.description}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
