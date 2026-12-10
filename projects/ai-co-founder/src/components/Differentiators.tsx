import { motion } from "framer-motion";
import { Network, Layers, TrendingUp } from "lucide-react";

const differentiators = [
  {
    icon: Network,
    title: "Multi‑Agent Architecture",
    description: "Coordinated agents for research, strategy, product, marketing, and growth—not a single generalist bot.",
  },
  {
    icon: Layers,
    title: "Full Stack, Production‑Ready",
    description: "Frontend, backend, AI layer, infrastructure, and security already engineered for 100K+ users.",
  },
  {
    icon: TrendingUp,
    title: "Revenue‑First Design",
    description: "Built around business models, Stripe, and MRR metrics from day one—not afterthought reporting.",
  },
];

const Differentiators = () => {
  return (
    <section className="py-24 relative">
      <div className="container px-4">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="text-center mb-16"
        >
          <h2 className="text-3xl md:text-4xl font-bold mb-4">
            Most AI tools give you a chat box.
            <br />
            <span className="text-gradient-primary">This gives you a co‑founder.</span>
          </h2>
        </motion.div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 max-w-6xl mx-auto">
          {differentiators.map((item, i) => (
            <motion.div
              key={i}
              initial={{ opacity: 0, y: 30 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: i * 0.15 }}
              className="relative group"
            >
              <div className="absolute -inset-1 rounded-2xl bg-gradient-to-r from-primary/20 to-secondary/20 opacity-0 group-hover:opacity-100 blur-xl transition-opacity duration-500" />
              <div className="relative h-full p-8 rounded-2xl bg-card border border-border group-hover:border-primary/30 transition-colors">
                <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-primary/20 to-primary/5 flex items-center justify-center mb-6">
                  <item.icon className="w-8 h-8 text-primary" />
                </div>
                <h3 className="text-xl font-semibold mb-3">{item.title}</h3>
                <p className="text-muted-foreground leading-relaxed">{item.description}</p>
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
};

export default Differentiators;
