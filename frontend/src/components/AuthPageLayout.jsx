import React from 'react';

export default function AuthPageLayout({ children, mode }) {
  const isRegister = mode === 'register';
  return (
    <section className={`sqms-auth-page sqms-auth-${mode}`} aria-label={isRegister ? 'Create a customer account' : 'Sign in'}>
      <div className="sqms-auth-decoration" aria-hidden="true" />
      <div className="sqms-auth-form-panel">
        {children}
      </div>
    </section>
  );
}
