import argparse


def parse_args():
    parser = argparse.ArgumentParser(description="Illustrative catalyst property trainer")
    parser.add_argument("--config", type=str, default="config.yaml")
    parser.add_argument("--batch_size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--optimizer", type=str, default="AdamW")
    parser.add_argument("--weight_decay", type=float, default=0.01)
    return parser.parse_args()


def train_loop(args):
    # Train on train split, select best checkpoint by validation MAE, evaluate on held-out test split.
    pass
