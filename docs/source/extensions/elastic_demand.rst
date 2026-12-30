.. _extension-elastic-demand:

Elastic Demand
==============

The **elastic_demand** extension makes selected end-use demands respond to the
cost of supplying them, following the elastic demand formulation of TIMES
(``TIMESED``). A demand may fall below its projection when supplying it becomes
expensive, or rise above it when supply becomes cheap. The model then maximises
total welfare (consumer plus producer surplus) instead of minimising cost alone,
and it stays a linear program.

It is disabled by default and enabled per run through configuration:

.. code-block:: toml

   extensions = ["elastic_demand"]

This is its only configuration setting: the demand curves and the base prices are
read from the input database. It supports the ``perfect_foresight``, ``build_only``
and ``check`` modes, and any other mode is refused, as the base prices come from a
single reference run over the whole horizon.

Workflow
--------

1. **Reference run.** Run the scenario with fixed demands (without the extension)
   and ``save_duals = true``. The dual of each demand constraint is the cost of
   supplying one more unit of that demand.
2. **Base prices.** Convert those duals to annual, undiscounted prices in the
   ``demand_base_price`` table:

   .. code-block:: bash

      python -m temoa.extensions.elastic_demand.base_prices INPUT_DB REFERENCE_SCENARIO

   Add ``--output-db`` if the reference run wrote its results to another database.
   Prices can also be entered or edited by hand.
3. **Demand curves.** Fill ``demand_elasticity`` for the demands that may respond.
4. **Elastic runs.** Run the policy scenarios with the extension enabled. The base
   prices stay those of the reference run: they anchor the demand curves.

Formulation
-----------

In each direction :math:`b` (``down`` or ``up``) the demand :math:`DEM_{r,p,d}` may
move by at most :math:`V_{r,p,d,b} \cdot DEM_{r,p,d}`, split into :math:`N_{r,p,d,b}`
equal steps. The step variable :math:`\textbf{ELS}_{r,p,d,b,j}` is the amount used of
step :math:`j`:

.. math::

   0 \le \textbf{ELS}_{r,p,d,b,j} \le \frac{V_{r,p,d,b} \cdot DEM_{r,p,d}}{N_{r,p,d,b}}

The demand constraint of an elastic demand, ``elastic_demand_constraint``, replaces
the core ``demand_constraint`` for that demand:

.. math::

   \sum_{I, T, V} \textbf{FOA}_{r,p,i,t,v,d}
   = DEM_{r,p,d} - \sum_j \textbf{ELS}_{r,p,d,\text{down},j}
   + \sum_j \textbf{ELS}_{r,p,d,\text{up},j}

Each step is valued at its midpoint on the constant-elasticity demand curve
through the base point :math:`(DEM_{r,p,d}, P^0_{r,p,d})`, with :math:`E_{r,p,d,b} > 0`
the magnitude of the own-price elasticity:

.. math::

   q_j = 1 \mp \left(j - \tfrac{1}{2}\right) \frac{V_{r,p,d,b}}{N_{r,p,d,b}},
   \qquad
   P_j = P^0_{r,p,d} \cdot q_j^{-1/E_{r,p,d,b}}

A step down adds the surplus lost, :math:`P_j \cdot \textbf{ELS}`, to the objective;
a step up subtracts the surplus gained. Like a variable cost, the annual value is
paid over the years of the period and discounted to the base year. A step is taken
while its price is on the right side of the marginal cost of supply, so the demand
settles where the two meet, to within one step.

The demand-specific distribution of the demand over the time slices is unchanged:
it applies to the demand met.

Tables
------

``demand_elasticity`` (``region``, ``period``, ``commodity``, ``direction``)
   ``elasticity`` (positive), ``max_variation`` (share of the demand, at most 1
   going down) and ``num_steps`` (a positive integer). Give a row for each
   direction the demand may move in.

``demand_base_price`` (``region``, ``period``, ``commodity``)
   ``price``: the annual, undiscounted cost of one more unit of the demand, in the
   model's cost units per demand unit. Required for every elastic demand, and
   positive.

``output_elastic_demand``
   For each elastic demand and scenario: the projection, the decrease and the
   increase, the demand met, and ``welfare_cost``, the loss of consumer surplus
   included in the objective (negative for a gain), discounted to the base year.

The objective values in ``output_objective`` include the welfare term, while
``output_cost`` holds the supply costs only.

Notes
-----

* A demand served by a single process is normally fixed directly. When it is
  elastic, its flows are not fixed: its elastic demand constraint holds the steps.
* For the same reason, a reference run without the extension saves no dual for a
  demand served by a single process. Enter its base price by hand, or make the
  reference run with the extension enabled, a ``down`` curve for that demand and a
  provisional base price well above any supply cost: no step is taken, and the dual
  of ``elastic_demand_constraint`` gives the base price.
* A demand whose dual is zero or negative gets no base price, and cannot be elastic.
* With a low elasticity and a large ``max_variation``, the prices of the last steps
  down grow very quickly (:math:`q^{-1/E}`) and may harm the numerical stability of
  the solve.
* More steps follow the curve more closely, at the cost of more variables.
* Unlike TIMES, which works per time slice, the steps apply to the annual demand.
