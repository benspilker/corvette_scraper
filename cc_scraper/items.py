# Define here the models for your scraped items
#
# See documentation in:
# https://docs.scrapy.org/en/latest/topics/items.html

import scrapy


class CorvettePartItem(scrapy.Item):
    part_number = scrapy.Field()
    variant_of = scrapy.Field()
    category_path = scrapy.Field()
    model_bucket = scrapy.Field()
    name = scrapy.Field()
    description = scrapy.Field()
    price = scrapy.Field()
    msrp = scrapy.Field()
    url = scrapy.Field()
