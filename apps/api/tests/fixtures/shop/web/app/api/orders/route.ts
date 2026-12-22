import { PrismaClient } from "@prisma/client";

const prisma = new PrismaClient();

export async function GET() {
  return Response.json(await prisma.order.findMany());
}

export async function POST(request: Request) {
  const order = await prisma.order.create({ data: await request.json() });
  return Response.json(order, { status: 201 });
}
