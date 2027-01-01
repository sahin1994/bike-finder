# Decisions

The choices that were not obvious, and why I made them.

## Training and live must agree

**One piece of code makes the clues for both.** On 59 moments in October (144,296 predictions), the training way and the live way gave identical results.

**The live feed has a reading every minute, but the models learned from one every 12 minutes.** So the live clues step back from now in 12-minute steps. With all readings, "bikes that left in the last hour" would count far more riders than the model has ever seen.

**The app runs no model.** The network predicts once a minute how fast bikes leave and arrive. The browser turns that into a chance for any walk. A test compares its math with the Python code.

## Models change only when a person says so

**The app never changes a model itself.** A button starts a job in Dagster, so every change is written down. Other websites cannot press these buttons.

**A hidden version cannot hurt the app.** If it breaks, that is counted as a problem, and the live answer has already been sent.

**Dagster and MLflow run next to Docker, not in it.** Docker on a Mac cannot use the graphics chip, and the network trains on it. The app keeps answering when they are off.

## Gaps are normal

**Nothing gets lost in a crash.** The recorder tells Kafka "done" only after a file is on disk. I killed the recorder and the clue maker and restarted Kafka, and no minute was missing.

**The computer may sleep.** Nothing is recorded then. Predictions that came due are marked "not seen", never right or wrong. After 8 hours of sleep, 39 of 100 warnings still come true, against 41 without the break (96 moments in October).

**A quiet night is no alarm.** The drift check compares the city with the same hour of the day in training.
