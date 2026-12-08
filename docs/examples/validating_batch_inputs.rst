.. _validating_batch_inputs:

Validating Inputs for Multiple TUFLOW Runs
==========================================

Use :func:`~pytuflow.validate_batch_inputs` to check the input files for
planned simulations before running TUFLOW. It does not run the solver
or modify the model.

The first example uses ``EG00_001.tcf`` from the
`TUFLOW Example Model Dataset <https://wiki.tuflow.com/TUFLOW_Example_Models>`_.

Checking a Model
----------------

Load the model and supply a list containing one empty flag string, as
this example does not require scenario or event selections. Use an absolute
control-file path for nested control-file resolution.

.. code-block:: pycon

    >>> from pathlib import Path
    >>> from pytuflow import TCF, validate_batch_inputs
    >>> model = TCF(Path('path/to/EG00_001.tcf').resolve())
    >>> result = validate_batch_inputs(model, [''])
    >>> result.validation.run_count
    1

The run count is one because one selection was supplied. Check
``result.passed`` before running the model. The findings depend on your
local copy of the example dataset.

.. code-block:: python

    for issue in result.issues:
        print(issue.run_index, issue.status, issue.path, issue.detail)

    for warning in result.warnings:
        print(warning.run_index, warning.path, warning.detail)

Issues identify failed checks, while warnings (such as CRS differences)
are advisory. See :class:`~pytuflow.BatchValidationResult` for the result
attributes.

Checking Multiple Simulations
-----------------------------

For a model with scenarios and events, pass the actual simulation flags
you intend to run. For example, for a model with Existing and Proposed
scenarios and Q10 and Q100 events:

.. code-block:: python

    run_flags = ['-s1 Existing -e1 Q10', '-s1 Proposed -e1 Q100']
    result = validate_batch_inputs(Path('runs/model.tcf').resolve(), run_flags)

The flags above are illustrative; replace them with the selections
from your model. The validator does not generate combinations for you.

Collecting Dependencies
-----------------------

Use :meth:`~pytuflow.TCF.collect_file_dependencies` on a parsed model
when you only need the referenced paths, without physical validation.

.. code-block:: python

    dependencies = model.collect_file_dependencies([''])
    for run in dependencies.runs:
        for reference in run.file_references:
            print(reference.path_pattern, reference.layer_pattern)

For inspection options, supported input formats and technical limitations,
see :class:`~pytuflow.ValidationOptions`,
:func:`~pytuflow.validate_dependencies` and
:func:`~pytuflow.validate_batch_inputs`.
