# Two-arm analysis (synthetic)

The two arms share the task, the network and the seed set. Curves below are
synthetic: they follow the textbook shape of each update rule and are not
training output.

## Return curve

{{ chart:returns }}

## Trust-region behaviour

{{ chart:kl }}

## Reading

The clipped arm tracks the trust-region arm on return while its mean KL stays
below the target; the seed spread is the only visible gap. This is a toy result:
it says nothing about real training runs or other tasks.