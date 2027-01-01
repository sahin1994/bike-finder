# Models

How the models were built and tested. The four notebooks show every step with its charts.

| Notebook | What it answers |
|---|---|
| [1. Explore the bike stations](../notebooks/01_explore_bike_stations.ipynb) | When and where do stations run empty, and what gives it away? |
| [2. The first models](../notebooks/02_first_models.ipynb) | Which model is best, and can we trust its percentages? |
| [3. Our own network](../notebooks/03_our_own_network.ipynb) | Does a network that sees the whole city beat LightGBM? (No, it is a tie) |
| [4. Arrivals and departures](../notebooks/04_arrivals_and_departures.ipynb) | Can one probability model answer any waiting time? (Yes) |

## The dates

| Dates (2026) | Used for |
|---|---|
| September 11 to 17 | History only, for clues like "same time last week" |
| September 18 to October 3 | Learning |
| October 4 to 10 | Tuning: it tells the models when to stop |
| October 11 to 31 | Comparing |
| November | Hidden. One final test at the very end |

The days are never mixed at random. Two readings 12 minutes apart are nearly the same, so a random mix would let a model remember the answers.

Every clue is also tested for peeking: cut away everything after some moment, build the clues again, and they must be the same.

## The simplest guess

"It stays as it is" is the guess to beat. On September and October 2026 (14.6 million examples):

| Question | How often the answer is yes | Of those, the guess finds | When the guess says yes, it is right |
|---|---|---|---|
| No bike in about 30 minutes? | 4.2% | 70% | 70% |
| No free dock in about 30 minutes? | 10.2% | 78% | 78% |

It is right 97.5% of the time for bikes, so accuracy says little. What counts is the 30% of empty stations it misses.

## Why the app uses "Arrivals and departures"

LightGBM scores the same at 30 minutes, and slightly better for free docks (47% of warnings come true, against 42%). But it needs a separate model for every question.

Arrivals and departures learns how fast bikes come and go, and the answers follow from the math of a birth-death chain. It was never trained on "two bikes" or "a free dock", and still gets the averages right. It is honest for every wait from 12 to 60 minutes.

One pair of speeds was too sure of itself. Riders come in bursts, and sometimes a truck brings 15 bikes at once. So the network describes three possible futures for each station, each with its own speeds and its own chance.

## The live versions

The live pipeline starts without history, so it doesn't know "the same time last week" at first. During training, I hide such clues in 30% of the examples. Tested on October 11 to 31, on 1.5 million moments, this many warnings come true:

| Situation | Arrivals and departures | LightGBM |
|---|---|---|
| All clues | 37.7% | 38.2% |
| Without last week | 37.7% | 38.0% |
| First day, no history at all | 35.8% | 35.6% |
| Stations it has never seen | 37.6% | not tested |

After this test, both learned from all days up to October 31. Only the live track record can tell how they do in winter.

## A rehearsal of retraining

`make rehearse` runs the whole path on real October days, in about 13 minutes. The first version knew the days up to October 17, and then two more weeks came in. Tested on October 27 to 31:

| Warnings that came true | Live version | New version |
|---|---|---|
| Arrivals and departures | 40.6% | 40.9% |
| LightGBM | 41.3% | 41.2% |

In a calm autumn, two more weeks change almost nothing. The app only calls a difference a win when it is bigger than luck.

## What to know about the data

- September 1 to 10 is almost empty. Good data starts on September 11.
- Readings in the archive are 12 minutes apart, so the answer comes about 24 or 36 minutes later, never at exactly 30.
- About 3.5% of the readings are from stations that are out of service. They are left out.
- The archive has weather forecasts too. Rain slows the traffic down, but LightGBM scored the same without it, so the live pipeline needs no weather service.
