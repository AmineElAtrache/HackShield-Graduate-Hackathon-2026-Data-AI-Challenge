import report from "../../results/common.json";

export const benchmarkMetrics = report.organizer_metrics;
export const benchmarkCases = report.organizer_cases;

export const illustratedDamage = [
  {
    id: "dent",
    name: "Dent",
    location: "Rear door panel",
  },
  {
    id: "scratch",
    name: "Paint Scratches",
    location: "Lower door surface",
  },
] as const;
