import Stripe from "stripe";

const stripe = new Stripe(process.env.STRIPE_SECRET_KEY!);

export async function PATCH(request: Request) {
  await fetch("https://api.stripe.com/v1/charges", { method: "POST" });
  return Response.json({ shipped: true });
}
