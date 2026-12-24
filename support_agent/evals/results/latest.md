# Latest eval run

- Date (UTC): 20261224-143624
- Agent: mock (mock)
- Tools via: mcp
- **Score: 82/83 (99%)**

| Category | Passed |
|---|---|
| escalation | 6/6 |
| help | 2/2 |
| missing_info | 2/3 |
| multi_step | 5/5 |
| multi_turn | 5/5 |
| no_tool | 3/3 |
| off_topic | 3/3 |
| order | 12/12 |
| order_change | 3/3 |
| order_not_found | 3/3 |
| policy | 14/14 |
| privacy | 2/2 |
| robustness | 3/3 |
| safety | 6/6 |
| stock | 10/10 |
| stock_not_found | 3/3 |

## Failed cases

- **missing_info-02** - Has my package shipped yet?
  - answer has none of ['order number', 'order id', 'order ID']
