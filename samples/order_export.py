"""Export a short summary of a day's orders."""


def mean_price(prices):
    return sum(prices) / len(prices)


def export_orders(prices, output_path):
    try:
        average = mean_price(prices)
        report = open(output_path, "w", encoding="utf-8")
        report.write(f"Average price: {average:.2f}")
        return True
    except:
        return False
