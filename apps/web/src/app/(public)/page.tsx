import { CapabilityStatus } from "@/components/capability-status";
import { Badge, ButtonLink } from "@/components/ui";
import { getCapabilities, getOptionalMe } from "@/lib/api";

const agents = [
  {
    id: "agent.network",
    tick: "bg-network",
    name: "Network",
    question: "Who does it talk to?",
    checks: "API calls, third-party services, CORS, data sent to outside domains",
    proof: "Source references today; captured requests are planned",
  },
  {
    id: "agent.security",
    tick: "bg-security",
    name: "Security",
    question: "How could it be abused?",
    checks: "Injection patterns, leaked secrets, vulnerable dependencies, live headers and TLS",
    proof: "Source lines, advisory IDs and captured responses today; safe reproductions are planned",
  },
  {
    id: "agent.functional",
    tick: "bg-functional",
    name: "Functional",
    question: "Does it do what you asked for?",
    checks: "Journeys you write for each feature, run in a real browser against your live site",
    proof: "A Playwright trace and screenshot for every run",
  },
  {
    id: "agent.product",
    tick: "bg-product",
    name: "Product",
    question: "Is it worth using?",
    checks: "Automated accessibility rules, speed and phone layout; with a language model, usability and feature-value opinions",
    proof: "Measurements and screenshots, kept apart from a model's opinion",
  },
];

const results = [
  {
    label: "Verified",
    tone: "bad",
    text: "A tool or a test run produced evidence. Only these affect scores or block a merge.",
  },
  {
    label: "Hypothesis",
    tone: "warn",
    text: "The model suspects a problem but nothing has confirmed it. It is listed, and never scored.",
  },
  {
    label: "Not covered",
    tone: "neutral",
    text: "The check could not run, and you see why. Missing coverage is never reported as a pass.",
  },
] as const;

const steps = [
  ["Describe it", "Say what the application is for and what each feature should do."],
  ["Submit it", "Give a public URL, a GitHub repository or a ZIP of the source."],
  ["Agents investigate", "Four agents work separately. A fifth compares and checks their findings."],
  ["Fix and compare", "Approve the fixes you want, run it again and see what changed."],
];

export default async function Landing() {
  const [me, capabilities] = await Promise.all([getOptionalMe(), getCapabilities()]);
  const find = (id: string) => capabilities?.find((c) => c.id === id);

  return (
    <>
      <section className="max-w-3xl pt-16 pb-20 sm:pt-24">
        <h1 className="text-4xl leading-[1.1] font-semibold tracking-tight sm:text-6xl">
          You built it with AI. Now find out if it holds up.
        </h1>
        <p className="mt-6 max-w-2xl text-lg text-muted">
          Vibe Audit AI examines an application&apos;s network, security, behaviour and usability, and
          shows the evidence behind every finding.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <ButtonLink href={me ? "/applications/new" : "/sign-up"}>Submit your application</ButtonLink>
          <ButtonLink href="/roadmap#builder" variant="secondary">
            Build an application (planned)
          </ButtonLink>
        </div>
        <p className="mt-5 max-w-xl text-sm text-muted">
          In development: today the Network agent maps an application from its source code, the Security agent
          checks the code, its dependencies and, with your permission, the live site, and the Functional agent
          runs the journeys you write in a browser. The Product agent measures accessibility rules, speed and phone
          layout, and labels a language model&apos;s usability opinions as opinions. Nothing is scored yet.
        </p>
      </section>

      <section aria-labelledby="agents">
        <h2 id="agents" className="text-2xl font-semibold tracking-tight">
          Four agents, four questions
        </h2>
        <ul className="mt-6 border-t border-line">
          {agents.map((agent) => (
            <li
              key={agent.id}
              className="grid gap-x-8 gap-y-3 border-b border-line py-6 md:grid-cols-[1fr_1.4fr_1.2fr]"
            >
              <div className="flex gap-4">
                <span className={`w-1 shrink-0 rounded-full ${agent.tick}`} aria-hidden />
                <div>
                  <h3 className="text-sm text-muted">{agent.name}</h3>
                  <p className="text-lg font-medium">{agent.question}</p>
                </div>
              </div>
              <p className="pl-5 text-muted md:pl-0">{agent.checks}</p>
              <div className="space-y-2 pl-5 md:pl-0">
                <p className="text-sm">
                  <span className="text-muted">Evidence: </span>
                  {agent.proof}
                </p>
                <CapabilityStatus capability={find(agent.id)} />
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="results" className="mt-24 grid gap-8 lg:grid-cols-[1fr_1.6fr]">
        <div>
          <h2 id="results" className="text-2xl font-semibold tracking-tight">
            What a result means
          </h2>
          <p className="mt-3 text-muted">
            Language models can sound certain and be wrong. A finding has to earn its label, and these
            rules are enforced in code.
          </p>
        </div>
        <dl className="divide-y divide-line rounded-lg border border-line bg-surface">
          {results.map((result) => (
            <div key={result.label} className="grid gap-2 p-5 sm:grid-cols-[8rem_1fr]">
              <dt>
                <Badge tone={result.tone}>{result.label}</Badge>
              </dt>
              <dd className="text-muted">{result.text}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="how" className="mt-24">
        <h2 id="how" className="text-2xl font-semibold tracking-tight">
          How an audit will work
        </h2>
        <ol className="mt-6 grid gap-x-8 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
          {steps.map(([title, text], index) => (
            <li key={title} className="border-t border-line-strong pt-4">
              <p className="font-mono text-sm text-muted">{index + 1}</p>
              <h3 className="mt-1 font-medium">{title}</h3>
              <p className="mt-1 text-sm text-muted">{text}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}
