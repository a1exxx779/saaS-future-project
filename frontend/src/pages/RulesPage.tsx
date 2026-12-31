import AutomationGuide from '../components/AutomationGuide';
import FixRules from '../components/FixRules';
import type { FixRulesProps } from '../components/FixRules';

/** What ZELQORA may do on each cluster, and whether somebody is asked first. */
export default function RulesPage(props: FixRulesProps) {
  return (
    <div className="zq-stack-lg">
      <AutomationGuide here="rules" />
      <FixRules {...props} />
    </div>
  );
}
