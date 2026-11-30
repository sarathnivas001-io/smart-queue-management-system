/**
 * CloseSessionConfirmModal Component.
 *
 * Implements Stage 9.10.6 Tasks 18, 19 & 20:
 * - Safe session closure confirmation modal.
 * - Displays session metrics, start timestamp, last allocated token, current serving token.
 * - Audits authoritative unfinished order information before closure.
 * - Explicitly warns and displays status breakdown if non-terminal orders exist.
 * - Explains effects of closure: new orders cannot enter, historical data preserved.
 * - Submits PATCH /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/close.
 * - Gracefully handles HTTP 409 Conflict, preserving the session as ACTIVE in the UI.
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { sessionService } from '../../services/sessionService.js';

export default function CloseSessionConfirmModal({
  isOpen,
  onClose,
  onSuccess,
  canteenId,
  counter,
  session,
}) {
  const { token } = useAuth();

  const [orderSummary, setOrderSummary] = useState(null);
  const [isLoadingSummary, setIsLoadingSummary] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);

  const abortControllerRef = useRef(null);

  // Load unfinished orders summary when modal opens
  useEffect(() => {
    if (isOpen && canteenId && counter?.id && session?.id) {
      setSubmitError(null);
      setIsSubmitting(false);
      setIsLoadingSummary(true);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      sessionService
        .getUnfinishedOrderSummary(canteenId, counter.id, session.id, {
          token,
          signal: controller.signal,
        })
        .then((summary) => {
          setOrderSummary(summary);
        })
        .catch((err) => {
          console.warn('[CloseSessionConfirmModal] Could not audit orders:', err);
          setOrderSummary({
            unfinishedCount: 0,
            breakdown: {},
            isComplete: false,
            error: err.message,
          });
        })
        .finally(() => {
          setIsLoadingSummary(false);
        });

      return () => {
        controller.abort();
      };
    }
  }, [isOpen, canteenId, counter?.id, session?.id, token]);

  // Escape key handler
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && !isSubmitting) {
        onClose();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, isSubmitting, onClose]);

  if (!isOpen || !session || !counter) return null;

  const unfinishedCount = orderSummary?.unfinishedCount ?? 0;
  const hasUnfinishedOrders = unfinishedCount > 0;

  const handleCloseSession = async () => {
    setIsSubmitting(true);
    setSubmitError(null);

    try {
      const closed = await sessionService.closeServiceSession(
        canteenId,
        counter.id,
        session.id,
        { token }
      );

      if (onSuccess) {
        onSuccess(closed);
      }
      onClose();
    } catch (err) {
      console.error('[CloseSessionConfirmModal] Error closing session:', err);
      if (err.status === 409) {
        // Backend rejection due to unfinished orders or race condition
        setSubmitError(
          err.message ||
            'Cannot close session: Non-terminal orders are still present. Please ensure all orders are completed or cancelled.'
        );
      } else if (err.status === 400) {
        setSubmitError(err.message || 'Session is already closed or invalid.');
      } else if (err.status === 403) {
        setSubmitError('Permission denied: Manager authority required for this counter.');
      } else {
        setSubmitError(err.message || 'Failed to close service session. Please try again.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="close-session-modal-title"
    >
      <div className="relative w-full max-w-lg p-6 bg-white dark:bg-slate-900 rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-800">
        {/* Header */}
        <div className="flex items-center justify-between pb-4 border-b border-slate-100 dark:border-slate-800">
          <div>
            <h2
              id="close-session-modal-title"
              className="text-xl font-bold text-slate-900 dark:text-white flex items-center gap-2"
            >
              <span>🔒</span> Close Service Session
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
              Counter #{counter.counter_number} ({counter.name})
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors"
            aria-label="Close modal"
          >
            ✕
          </button>
        </div>

        {/* Global Error Banner */}
        {submitError && (
          <div
            className="p-3 my-4 text-sm text-red-700 bg-red-50 dark:bg-red-950/40 dark:text-red-300 rounded-xl border border-red-200 dark:border-red-900"
            role="alert"
          >
            <p className="font-semibold">Closure Rejected</p>
            <p className="mt-1 text-xs">{submitError}</p>
          </div>
        )}

        {/* Session Details Card */}
        <div className="my-4 p-4 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700 space-y-2 text-sm">
          <div className="flex justify-between items-center">
            <span className="text-slate-500 dark:text-slate-400">Session Name:</span>
            <span className="font-semibold text-slate-900 dark:text-white">
              {session.session_name}
            </span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-slate-500 dark:text-slate-400">Session ID:</span>
            <span className="font-mono text-slate-700 dark:text-slate-300">#{session.id}</span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-slate-500 dark:text-slate-400">Started At:</span>
            <span className="text-slate-700 dark:text-slate-300">
              {session.start_time
                ? new Date(session.start_time).toLocaleTimeString([], {
                    hour: '2-digit',
                    minute: '2-digit',
                  })
                : '—'}
            </span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-slate-500 dark:text-slate-400">Tokens Issued:</span>
            <span className="font-mono font-bold text-slate-900 dark:text-white">
              {session.last_token_number ?? 0}
            </span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-slate-500 dark:text-slate-400">Serving Token:</span>
            <span className="font-mono font-bold text-primary-600 dark:text-primary-400">
              {session.current_serving_token ?? 0}
            </span>
          </div>
        </div>

        {/* Unfinished Orders Audit */}
        <div className="my-4">
          {isLoadingSummary ? (
            <div className="p-3 text-xs text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-800/40 rounded-xl flex items-center gap-2">
              <span className="w-3 h-3 border-2 border-primary-500 border-t-transparent rounded-full animate-spin" />
              Auditing unfinished orders in this session...
            </div>
          ) : hasUnfinishedOrders ? (
            <div
              className="p-3 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900 rounded-xl text-xs text-amber-800 dark:text-amber-200 space-y-1.5"
              role="alert"
            >
              <div className="flex items-center gap-2 font-bold text-amber-900 dark:text-amber-100">
                <span>⚠️</span>
                <span>{unfinishedCount} Unfinished Order(s) Detected</span>
              </div>
              <p>
                A service session cannot be closed while non-terminal orders exist.
              </p>
              <div className="flex flex-wrap gap-2 pt-1 font-mono text-xs">
                {orderSummary?.breakdown?.PENDING > 0 && (
                  <span className="px-2 py-0.5 bg-amber-100 dark:bg-amber-900/60 rounded">
                    Pending: {orderSummary.breakdown.PENDING}
                  </span>
                )}
                {orderSummary?.breakdown?.PLACED > 0 && (
                  <span className="px-2 py-0.5 bg-blue-100 dark:bg-blue-900/60 text-blue-800 dark:text-blue-200 rounded">
                    Placed: {orderSummary.breakdown.PLACED}
                  </span>
                )}
                {orderSummary?.breakdown?.IN_PREPARATION > 0 && (
                  <span className="px-2 py-0.5 bg-purple-100 dark:bg-purple-900/60 text-purple-800 dark:text-purple-200 rounded">
                    In Prep: {orderSummary.breakdown.IN_PREPARATION}
                  </span>
                )}
                {orderSummary?.breakdown?.READY_FOR_PICKUP > 0 && (
                  <span className="px-2 py-0.5 bg-emerald-100 dark:bg-emerald-900/60 text-emerald-800 dark:text-emerald-200 rounded">
                    Ready: {orderSummary.breakdown.READY_FOR_PICKUP}
                  </span>
                )}
              </div>
              <p className="pt-1 text-[11px] text-amber-700 dark:text-amber-300">
                Please complete fulfillment or cancel outstanding orders before closing this session.
              </p>
            </div>
          ) : (
            <div className="p-3 bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 rounded-xl text-xs text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
              <span>✓</span>
              <span>All orders have reached terminal status (Completed/Cancelled). Ready for safe closure.</span>
            </div>
          )}
        </div>

        {/* Explanation of Closure Effects */}
        <div className="p-3 bg-slate-50 dark:bg-slate-800/40 rounded-xl text-xs text-slate-500 dark:text-slate-400 space-y-1">
          <p className="font-semibold text-slate-700 dark:text-slate-300">Closure Rules:</p>
          <ul className="list-disc list-inside space-y-0.5">
            <li>New orders cannot enter a closed service session.</li>
            <li>Historical orders and allocated tokens remain completely intact.</li>
            <li>The counter remains active and eligible for a fresh session later.</li>
          </ul>
        </div>

        {/* Action Buttons */}
        <div className="flex items-center justify-end gap-3 pt-4 mt-4 border-t border-slate-100 dark:border-slate-800">
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            className="px-4 py-2 text-sm font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-xl transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleCloseSession}
            disabled={isSubmitting || hasUnfinishedOrders}
            className={`px-4 py-2 text-sm font-medium text-white rounded-xl shadow-sm focus:outline-none focus:ring-2 focus:ring-red-500 transition-colors flex items-center gap-2 ${
              hasUnfinishedOrders
                ? 'bg-slate-400 dark:bg-slate-700 cursor-not-allowed opacity-60'
                : 'bg-red-600 hover:bg-red-700'
            }`}
          >
            {isSubmitting ? (
              <>
                <span className="inline-block w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                Closing Session...
              </>
            ) : hasUnfinishedOrders ? (
              'Unfinished Orders Present'
            ) : (
              'Confirm & Close Session'
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
