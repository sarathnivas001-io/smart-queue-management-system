/**
 * Cart Context for SQMS Customer Ordering.
 *
 * Implements Stage 9.7:
 * - Scoped strictly to: customer, canteen, counter, and active service session.
 * - Prevents combining items from different canteens, counters, or sessions.
 * - Persisted in sessionStorage isolated per authenticated customer user ID.
 * - Cleared automatically on user logout or upon confirmed successful order.
 * - Provides display price estimates; backend prices remain authoritative.
 */

import React, { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import { useAuth } from './AuthContext.jsx';

const CartContext = createContext(null);

const STORAGE_PREFIX = 'sqms_cart_';

export function CartProvider({ children }) {
  const { user, isAuthenticated } = useAuth();
  const userId = user?.id || null;

  const [items, setItems] = useState([]);
  const [scope, setScope] = useState(null); // { canteenId, canteenName, counterId, counterNumber, counterName, sessionId, sessionName }
  const [isRestored, setIsRestored] = useState(false);

  const storageKey = useMemo(() => {
    return userId ? `${STORAGE_PREFIX}${userId}` : null;
  }, [userId]);

  // 1. Restore Cart from sessionStorage for the current authenticated user
  useEffect(() => {
    if (!isAuthenticated || !storageKey) {
      setItems([]);
      setScope(null);
      setIsRestored(true);
      return;
    }

    try {
      const raw = sessionStorage.getItem(storageKey);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (
          parsed &&
          Array.isArray(parsed.items) &&
          parsed.scope &&
          parsed.scope.canteenId &&
          parsed.scope.counterId &&
          parsed.scope.sessionId
        ) {
          setItems(parsed.items);
          setScope(parsed.scope);
        } else {
          sessionStorage.removeItem(storageKey);
          setItems([]);
          setScope(null);
        }
      } else {
        setItems([]);
        setScope(null);
      }
    } catch (err) {
      console.warn('Failed to restore cart from sessionStorage:', err);
      setItems([]);
      setScope(null);
    } finally {
      setIsRestored(true);
    }
  }, [isAuthenticated, storageKey]);

  // 2. Persist Cart changes to sessionStorage
  useEffect(() => {
    if (!isRestored || !storageKey) return;

    try {
      if (items.length > 0 && scope) {
        sessionStorage.setItem(
          storageKey,
          JSON.stringify({
            items,
            scope,
            savedAt: Date.now(),
          })
        );
      } else {
        sessionStorage.removeItem(storageKey);
      }
    } catch (err) {
      console.warn('Failed to save cart to sessionStorage:', err);
    }
  }, [items, scope, storageKey, isRestored]);

  // Check if given context matches active cart scope
  const isScopeMatching = useCallback(
    (canteenId, counterId, sessionId) => {
      if (!scope) return true;
      return (
        String(scope.canteenId) === String(canteenId) &&
        String(scope.counterId) === String(counterId) &&
        String(scope.sessionId) === String(sessionId)
      );
    },
    [scope]
  );

  // Add Item to Cart
  const addItem = useCallback(
    (item, targetScope) => {
      // Validate positive quantity
      const addQty = Math.max(1, Math.min(100, item.quantity || 1));

      // Validate Scope
      if (
        scope &&
        items.length > 0 &&
        !isScopeMatching(targetScope.canteenId, targetScope.counterId, targetScope.sessionId)
      ) {
        return {
          success: false,
          reason: 'SCOPE_MISMATCH',
          currentScope: scope,
          attemptedScope: targetScope,
        };
      }

      setScope((prevScope) => prevScope || targetScope);

      setItems((prevItems) => {
        const existingIndex = prevItems.findIndex(
          (i) => i.menu_item_id === item.menu_item_id
        );

        if (existingIndex >= 0) {
          // Increase existing item quantity (capped at 100)
          const updated = [...prevItems];
          const newQty = Math.min(100, updated[existingIndex].quantity + addQty);
          updated[existingIndex] = {
            ...updated[existingIndex],
            quantity: newQty,
            notes: item.notes || updated[existingIndex].notes || null,
          };
          return updated;
        }

        // Add fresh item
        return [
          ...prevItems,
          {
            menu_item_id: item.menu_item_id,
            name: item.name,
            price: Number(item.price),
            quantity: addQty,
            notes: item.notes ? item.notes.trim() : null,
            image_url: item.image_url || null,
          },
        ];
      });

      return { success: true };
    },
    [scope, items.length, isScopeMatching]
  );

  // Remove Item
  const removeItem = useCallback((menuItemId) => {
    setItems((prevItems) => {
      const remaining = prevItems.filter((i) => i.menu_item_id !== menuItemId);
      if (remaining.length === 0) {
        setScope(null);
      }
      return remaining;
    });
  }, []);

  // Update Item Quantity (1 to 100; if <= 0 removes item)
  const updateQuantity = useCallback((menuItemId, newQuantity) => {
    const qty = parseInt(newQuantity, 10);
    if (isNaN(qty) || qty <= 0) {
      setItems((prevItems) => {
        const remaining = prevItems.filter((i) => i.menu_item_id !== menuItemId);
        if (remaining.length === 0) {
          setScope(null);
        }
        return remaining;
      });
      return;
    }

    const cappedQty = Math.min(100, qty);
    setItems((prevItems) =>
      prevItems.map((item) =>
        item.menu_item_id === menuItemId ? { ...item, quantity: cappedQty } : item
      )
    );
  }, []);

  // Update Item Price (for live price synchronization)
  const updateItemPrice = useCallback((menuItemId, newPrice) => {
    const numPrice = Number(newPrice);
    if (isNaN(numPrice) || numPrice < 0) return;
    setItems((prevItems) =>
      prevItems.map((item) =>
        item.menu_item_id === menuItemId ? { ...item, price: numPrice } : item
      )
    );
  }, []);

  // Update Item Notes
  const updateItemNotes = useCallback((menuItemId, notes) => {
    const cleanNotes = notes && notes.trim() ? notes.trim().slice(0, 255) : null;
    setItems((prevItems) =>
      prevItems.map((item) =>
        item.menu_item_id === menuItemId ? { ...item, notes: cleanNotes } : item
      )
    );
  }, []);

  // Clear Cart
  const clearCart = useCallback(() => {
    setItems([]);
    setScope(null);
    if (storageKey) {
      sessionStorage.removeItem(storageKey);
    }
  }, [storageKey]);

  // Derived calculations
  const totalItems = useMemo(() => {
    return items.reduce((sum, item) => sum + item.quantity, 0);
  }, [items]);

  const estimatedTotal = useMemo(() => {
    const total = items.reduce((sum, item) => sum + item.price * item.quantity, 0);
    return Math.round(total * 100) / 100;
  }, [items]);

  const value = {
    items,
    scope,
    totalItems,
    estimatedTotal,
    addItem,
    removeItem,
    updateQuantity,
    updateItemNotes,
    updateItemPrice,
    clearCart,
    isScopeMatching,
    isRestored,
  };

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart() {
  const context = useContext(CartContext);
  if (!context) {
    throw new Error('useCart must be used within a CartProvider');
  }
  return context;
}

export default CartContext;
