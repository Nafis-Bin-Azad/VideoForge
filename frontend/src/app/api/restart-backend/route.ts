import {health, manage} from "@/lib/managed-runtime";
export const GET=health;
export function POST(req: Request) { return manage(req,"restart"); }
