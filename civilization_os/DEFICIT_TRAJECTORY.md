# Deficit trajectory dashboard

`civilization_os.deficit_trajectory` is a dependency-free component that
tracks each agent/resource deficit, its tick-over-tick delta, urgency, and
consecutive growth streak. A need is flagged after two positive deltas in
adjacent ticks; missing data breaks the streak.

```python
from civilization_os.deficit_trajectory import DeficitDashboard, NeedReading

dashboard = DeficitDashboard()
dashboard.add_tick(1, {"medic": {"supplies": NeedReading(12, urgency=60)}})
dashboard.add_tick(2, {"medic": {"supplies": NeedReading(14, urgency=72)}})
dashboard.add_tick(3, {"medic": {"supplies": NeedReading(17, urgency=88)}})

print(dashboard.flagged_needs())
dashboard.render_html()  # self-contained static dashboard
dashboard.to_dict()      # JSON-ready history and current flags
```

Readings can also be plain numbers or mappings such as
`{"deficit": 17, "urgency": 88}`. Urgency defaults to the deficit when it is
omitted. Default low/medium/high/critical bands are 0/20/50/80 and are
configurable in the constructor.

Civilization OS records normalized resource deficits automatically after each
simulation tick. Fetch JSON history from `GET /api/deficits`, or open
`GET /api/deficits/dashboard` for the self-contained HTML view.
