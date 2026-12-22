"use client";

export default function Orders() {
  async function load() {
    const res = await fetch("/api/orders");
    return res.json();
  }
  async function ship(id: string) {
    await fetch(`/api/orders/${id}`, {
      method: "PATCH",
    });
  }
  async function refund() {
    await fetch("/api/refunds", { method: "POST" });
  }
  return null;
}
