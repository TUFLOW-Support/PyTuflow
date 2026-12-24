model = ...   # the TCF that was validated
report = ...  # the ValidationReport returned by the validation

# create a 2 level grouping
#  Level 1: first level is the simulation
#  Level 2: within each simulation, group issues by control file
issues_grouped = {}
for finding in report.issues:
    run_detail = f'Simulation {finding.run_index}: {finding.flags}'
    if not finding.input_uuid:  # e.g. a 'context' finding is not linked to an input
        print(f'{run_detail}:\n  {finding.detail}')
        continue
    inp = model.input(finding.input_uuid)
    issues_grouped.setdefault(run_detail, {}).setdefault(inp.parent, []).append((inp, finding.detail))

# print grouped findings
for run_detail, cf_group in issues_grouped.items():
    print(run_detail)
    for cf, issues in cf_group.items():
        print(f'    Control File:  {cf}')
        for inp, detail in issues:
            print(
                f'        Input:           line {inp.line_number}: {inp}\n'
                f'        Reported Issue:  {detail}\n'
            )
