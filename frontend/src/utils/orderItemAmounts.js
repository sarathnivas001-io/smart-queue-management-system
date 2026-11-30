/**
 * Formats the monetary fields returned by the backend OrderItemResponse.
 * Amounts are display-only; PostgreSQL/Decimal values remain authoritative.
 */
export function formatOrderItemAmounts(item) {
  const formatAmount = (value) => {
    const amount = Number(value);
    return Number.isFinite(amount) ? amount.toFixed(2) : '-';
  };

  return {
    unitPrice: formatAmount(item?.unit_price),
    subtotal: formatAmount(item?.subtotal),
  };
}
