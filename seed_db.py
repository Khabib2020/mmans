from app import app, db, Product, Cell, User
from datetime import datetime

with app.app_context():
    # Создаем структуру ячеек
    if Cell.query.count() == 0:
        racks = ['A', 'B', 'C', 'D']
        for rack in racks:
            for shelf in range(1, 5):
                for row in range(1, 7):
                    code = f"{rack}-{shelf:02d}-{row:02d}"
                    cell = Cell(code=code, rack=rack, shelf=str(shelf), row=str(row))
                    db.session.add(cell)
    
    # Создаем тестовые товары
    if Product.query.count() == 0:
        test_products = [
            ("4601234567890", "Смартфон Galaxy S23", 15, "шт", 59999),
            ("4601234567891", "Ноутбук MacBook Air", 8, "шт", 89999),
            ("4601234567892", "Беспроводные наушники", 25, "шт", 4999),
            ("4601234567893", "Зарядное устройство", 50, "шт", 1299),
            ("4601234567894", "Чехол для телефона", 30, "шт", 999),
            ("4601234567895", "Внешний SSD 1TB", 12, "шт", 7999),
            ("4601234567896", "Мышка беспроводная", 20, "шт", 1499),
            ("4601234567897", "Клавиатура механическая", 10, "шт", 4999),
        ]
        for barcode, name, qty, unit, price in test_products:
            product = Product(barcode=barcode, name=name, quantity=qty, unit=unit, price=price, min_quantity=5)
            db.session.add(product)
    
    # Создаем пользователей
    if User.query.count() == 0:
        admin = User(username='admin', password='admin123', role='admin')
        worker = User(username='worker', password='worker123', role='worker')
        db.session.add_all([admin, worker])
    
    db.session.commit()
    print("База данных заполнена тестовыми данными!")