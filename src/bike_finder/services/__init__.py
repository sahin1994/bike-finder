"""The small programs of the live pipeline. Each does one thing and talks through Kafka:

collector -> [readings] -> recorder                  (saves the readings as Parquet files)
                        -> clue_maker -> [clues] -> predictor (one for each model)
                        -> checker                   (compares old predictions with what happened)
"""
