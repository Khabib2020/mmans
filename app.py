from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from datetime import datetime
import os
import io
import json
from PIL import Image
import barcode
from barcode.writer import ImageWriter
from pyzbar.pyzbar import decode

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-this'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///warehouse.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ==================== МОДЕЛИ ДАННЫХ ====================

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), default='worker')  # admin, worker

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    barcode = db.Column(db.String(100), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(500))
    quantity = db.Column(db.Integer, default=0)
    min_quantity = db.Column(db.Integer, default=0)  # Минимальный остаток для уведомлений
    unit = db.Column(db.String(20), default='шт')
    price = db.Column(db.Float, default=0)

class Cell(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)  # Например "A-01-03"
    rack = db.Column(db.String(20))      # Стеллаж
    shelf = db.Column(db.String(20))     # Полка
    row = db.Column(db.String(20))       # Ряд
    is_empty = db.Column(db.Boolean, default=True)
    current_product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=True)
    current_quantity = db.Column(db.Integer, default=0)

class Movement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    product = db.relationship('Product', backref='movements')
    cell_id = db.Column(db.Integer, db.ForeignKey('cell.id'), nullable=True)
    cell = db.relationship('Cell', backref='movements')
    movement_type = db.Column(db.String(20))  # receive, ship, move
    quantity = db.Column(db.Integer, nullable=False)
    from_cell_id = db.Column(db.Integer, nullable=True)
    to_cell_id = db.Column(db.Integer, nullable=True)
    created_by = db.Column(db.String(80))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    note = db.Column(db.String(500))

class InventoryItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    inventory_session = db.Column(db.String(50))  # Номер сессии инвентаризации
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    product = db.relationship('Product')
    cell_id = db.Column(db.Integer, db.ForeignKey('cell.id'), nullable=False)
    cell = db.relationship('Cell')
    expected_quantity = db.Column(db.Integer)  # Ожидаемое количество
    actual_quantity = db.Column(db.Integer)    # Фактическое количество
    is_checked = db.Column(db.Boolean, default=False)
    discrepancy = db.Column(db.Integer)        # Расхождение

# ==================== ФУНКЦИИ ДЛЯ ШТРИХКОДОВ ====================

def generate_barcode_image(barcode_value):
    """Генерирует изображение штрихкода Code128"""
    try:
        barcode_class = barcode.get_barcode_class('code128')
        barcode_obj = barcode_class(barcode_value, writer=ImageWriter())
        
        # Сохраняем в байтовый поток
        buffer = io.BytesIO()
        barcode_obj.write(buffer)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        print(f"Barcode generation error: {e}")
        return None

def decode_barcode_from_file(image_file):
    """Декодирует штрихкод из загруженного изображения"""
    try:
        image = Image.open(image_file)
        decoded_objects = decode(image)
        if decoded_objects:
            return decoded_objects[0].data.decode('utf-8')
        return None
    except Exception as e:
        print(f"Barcode decode error: {e}")
        return None

# ==================== ХЕЛПЕРЫ ДЛЯ СКЛАДА ====================

def find_free_cell():
    """Находит первую свободную ячейку"""
    return Cell.query.filter_by(is_empty=True).first()

def update_product_total_quantity(product_id):
    """Пересчитывает общее количество товара по всем ячейкам"""
    product = Product.query.get(product_id)
    if product:
        cells = Cell.query.filter_by(current_product_id=product_id)
        total = sum(cell.current_quantity for cell in cells if cell.current_quantity)
        product.quantity = total
        db.session.commit()

def find_cell_for_product(product_id):
    """Находит ячейку, где уже лежит этот товар"""
    return Cell.query.filter_by(current_product_id=product_id, is_empty=False).first()

# ==================== АУТЕНТИФИКАЦИЯ ====================

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        
        # Внимание! В реальном приложении используйте хеширование паролей
        if user and user.password == password:
            login_user(user)
            return redirect(url_for('index'))
        flash('Неверное имя пользователя или пароль', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# ==================== ОСНОВНЫЕ МАРШРУТЫ ====================

@app.route('/')
@login_required
def index():
    # Статистика для дашборда
    total_products = Product.query.count()
    total_cells = Cell.query.count()
    filled_cells = Cell.query.filter_by(is_empty=False).count()
    low_stock = Product.query.filter(Product.quantity <= Product.min_quantity).count()
    recent_movements = Movement.query.order_by(Movement.created_at.desc()).limit(10).all()
    
    return render_template('index.html',
                         total_products=total_products,
                         total_cells=total_cells,
                         filled_cells=filled_cells,
                         low_stock=low_stock,
                         recent_movements=recent_movements)

# ==================== УПРАВЛЕНИЕ ТОВАРАМИ ====================

@app.route('/products')
@login_required
def products():
    products = Product.query.all()
    return render_template('products.html', products=products)

@app.route('/product/add', methods=['GET', 'POST'])
@login_required
def add_product():
    if request.method == 'POST':
        barcode_val = request.form['barcode']
        name = request.form['name']
        description = request.form.get('description', '')
        min_quantity = int(request.form.get('min_quantity', 0))
        unit = request.form['unit']
        price = float(request.form.get('price', 0))
        
        # Автоматическая генерация штрихкода, если не введен
        if not barcode_val:
            barcode_val = f"460{datetime.now().strftime('%Y%m%d%H%M%S')}"
        
        product = Product(
            barcode=barcode_val,
            name=name,
            description=description,
            min_quantity=min_quantity,
            unit=unit,
            price=price
        )
        db.session.add(product)
        db.session.commit()
        
        flash(f'Товар "{name}" добавлен', 'success')
        return redirect(url_for('products'))
    
    return render_template('product_form.html', product=None)

@app.route('/product/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_product(id):
    product = Product.query.get_or_404(id)
    
    if request.method == 'POST':
        product.name = request.form['name']
        product.description = request.form.get('description', '')
        product.min_quantity = int(request.form.get('min_quantity', 0))
        product.unit = request.form['unit']
        product.price = float(request.form.get('price', 0))
        db.session.commit()
        
        flash(f'Товар "{product.name}" обновлен', 'success')
        return redirect(url_for('products'))
    
    return render_template('product_form.html', product=product)

@app.route('/product/delete/<int:id>')
@login_required
def delete_product(id):
    product = Product.query.get_or_404(id)
    name = product.name
    
    # Проверяем, есть ли товар на складе
    cells_with_product = Cell.query.filter_by(current_product_id=id).first()
    if cells_with_product:
        flash(f'Нельзя удалить товар "{name}" — он есть на складе', 'danger')
    else:
        db.session.delete(product)
        db.session.commit()
        flash(f'Товар "{name}" удален', 'success')
    
    return redirect(url_for('products'))

# ==================== УПРАВЛЕНИЕ ЯЧЕЙКАМИ ====================

@app.route('/cells')
@login_required
def cells():
    cells = Cell.query.all()
    return render_template('cells.html', cells=cells)

@app.route('/cell/add', methods=['POST'])
@login_required
def add_cell():
    code = request.form['code']
    rack = request.form.get('rack', '')
    shelf = request.form.get('shelf', '')
    row = request.form.get('row', '')
    
    cell = Cell(code=code, rack=rack, shelf=shelf, row=row, is_empty=True)
    db.session.add(cell)
    db.session.commit()
    
    flash(f'Ячейка "{code}" добавлена', 'success')
    return redirect(url_for('cells'))

@app.route('/cell/delete/<int:id>')
@login_required
def delete_cell(id):
    cell = Cell.query.get_or_404(id)
    if not cell.is_empty:
        flash(f'Нельзя удалить ячейку "{cell.code}" — она занята', 'danger')
    else:
        db.session.delete(cell)
        db.session.commit()
        flash(f'Ячейка "{cell.code}" удалена', 'success')
    return redirect(url_for('cells'))

# ==================== ПРИЕМКА ТОВАРА ====================

@app.route('/receive', methods=['GET', 'POST'])
@login_required
def receive():
    if request.method == 'POST':
        barcode = request.form['barcode']
        quantity = int(request.form['quantity'])
        
        product = Product.query.filter_by(barcode=barcode).first()
        if not product:
            flash(f'Товар со штрихкодом {barcode} не найден', 'danger')
            return redirect(url_for('receive'))
        
        # Ищем ячейку
        cell = find_cell_for_product(product.id)
        if not cell:
            cell = find_free_cell()
        
        if not cell:
            flash('Нет свободных ячеек!', 'danger')
            return redirect(url_for('receive'))
        
        # Обновляем или создаем размещение
        if cell.current_product_id == product.id:
            cell.current_quantity += quantity
        else:
            cell.current_product_id = product.id
            cell.current_quantity = quantity
            cell.is_empty = False
        
        # Обновляем общее количество
        product.quantity += quantity
        
        # Записываем движение
        movement = Movement(
            product_id=product.id,
            cell_id=cell.id,
            movement_type='receive',
            quantity=quantity,
            created_by=current_user.username,
            note=f'Приемка в ячейку {cell.code}'
        )
        db.session.add(movement)
        db.session.commit()
        
        flash(f'Принято {quantity} {product.unit} товара "{product.name}" в ячейку {cell.code}', 'success')
        return redirect(url_for('receive'))
    
    products = Product.query.all()
    cells = Cell.query.all()
    return render_template('receive.html', products=products, cells=cells)

@app.route('/api/barcode/product/<barcode>')
@login_required
def api_get_product_by_barcode(barcode):
    product = Product.query.filter_by(barcode=barcode).first()
    if product:
        return jsonify({
            'id': product.id,
            'barcode': product.barcode,
            'name': product.name,
            'unit': product.unit,
            'price': product.price
        })
    return jsonify({'error': 'Товар не найден'}), 404

# ==================== ОТГРУЗКА ТОВАРА ====================

@app.route('/ship', methods=['GET', 'POST'])
@login_required
def ship():
    if request.method == 'POST':
        barcode = request.form['barcode']
        quantity = int(request.form['quantity'])
        
        product = Product.query.filter_by(barcode=barcode).first()
        if not product:
            flash(f'Товар со штрихкодом {barcode} не найден', 'danger')
            return redirect(url_for('ship'))
        
        # Проверяем, есть ли товар на складе
        if product.quantity < quantity:
            flash(f'Недостаточно товара. Доступно: {product.quantity} {product.unit}', 'danger')
            return redirect(url_for('ship'))
        
        # Находим ячейку с этим товаром
        cell = Cell.query.filter_by(current_product_id=product.id, is_empty=False).first()
        if not cell:
            flash(f'Товар не найден на складе', 'danger')
            return redirect(url_for('ship'))
        
        # Отгружаем из ячейки
        cell.current_quantity -= quantity
        if cell.current_quantity <= 0:
            cell.current_product_id = None
            cell.current_quantity = 0
            cell.is_empty = True
        
        # Обновляем общее количество
        product.quantity -= quantity
        
        # Записываем движение
        movement = Movement(
            product_id=product.id,
            cell_id=cell.id,
            movement_type='ship',
            quantity=quantity,
            created_by=current_user.username,
            note=f'Отгрузка из ячейки {cell.code}'
        )
        db.session.add(movement)
        db.session.commit()
        
        flash(f'Отгружено {quantity} {product.unit} товара "{product.name}" из ячейки {cell.code}', 'success')
        return redirect(url_for('ship'))
    
    products = Product.query.all()
    return render_template('ship.html', products=products)

# ==================== ИНВЕНТАРИЗАЦИЯ ====================

@app.route('/inventory', methods=['GET', 'POST'])
@login_required
def inventory():
    # Генерируем номер сессии
    session_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'start':
            # Начинаем новую инвентаризацию
            # Очищаем предыдущие записи этой сессии
            InventoryItem.query.filter_by(inventory_session=session_id).delete()
            
            # Создаем записи для всех товаров на складе
            cells_with_products = Cell.query.filter(Cell.is_empty == False).all()
            for cell in cells_with_products:
                inv_item = InventoryItem(
                    inventory_session=session_id,
                    product_id=cell.current_product_id,
                    cell_id=cell.id,
                    expected_quantity=cell.current_quantity,
                    actual_quantity=0,
                    is_checked=False
                )
                db.session.add(inv_item)
            db.session.commit()
            flash('Инвентаризация начата', 'success')
        
        elif action == 'scan':
            barcode = request.form.get('barcode')
            actual_qty = int(request.form.get('actual_quantity', 1))
            
            product = Product.query.filter_by(barcode=barcode).first()
            if not product:
                flash('Товар не найден', 'danger')
            else:
                # Ищем позицию в текущей инвентаризации
                inv_item = InventoryItem.query.filter_by(
                    inventory_session=session_id,
                    product_id=product.id
                ).first()
                
                if inv_item:
                    inv_item.actual_quantity = actual_qty
                    inv_item.is_checked = True
                    inv_item.discrepancy = inv_item.actual_quantity - inv_item.expected_quantity
                    db.session.commit()
                    flash(f'Отсканирован товар "{product.name}"', 'success')
                else:
                    flash(f'Товар "{product.name}" не числится на складе', 'warning')
        
        elif action == 'complete':
            # Завершаем инвентаризацию
            items = InventoryItem.query.filter_by(inventory_session=session_id).all()
            for item in items:
                if item.is_checked:
                    # Обновляем реальные остатки
                    cell = Cell.query.get(item.cell_id)
                    if cell:
                        cell.current_quantity = item.actual_quantity
                        if item.actual_quantity == 0:
                            cell.is_empty = True
                            cell.current_product_id = None
                    # Обновляем общее количество товара
                    product = Product.query.get(item.product_id)
                    if product:
                        update_product_total_quantity(product.id)
            db.session.commit()
            flash('Инвентаризация завершена', 'success')
            return redirect(url_for('inventory'))
    
    # Получаем текущие результаты
    inv_items = InventoryItem.query.filter_by(inventory_session=session_id).all()
    total_scanned = len([i for i in inv_items if i.is_checked])
    total_expected = len(inv_items)
    discrepancies = [i for i in inv_items if i.discrepancy and i.discrepancy != 0]
    
    return render_template('inventory.html',
                         session_id=session_id,
                         inv_items=inv_items,
                         total_scanned=total_scanned,
                         total_expected=total_expected,
                         discrepancies=discrepancies)

# ==================== ИСТОРИЯ ДВИЖЕНИЙ ====================

@app.route('/movements')
@login_required
def movements():
    movements = Movement.query.order_by(Movement.created_at.desc()).all()
    return render_template('movements.html', movements=movements)

# ==================== ОТЧЕТЫ ====================

@app.route('/reports')
@login_required
def reports():
    # Статистика по товарам
    products = Product.query.all()
    cells = Cell.query.all()
    
    # Расчет общей стоимости
    total_value = sum(p.quantity * p.price for p in products)
    
    # Товары с низкими остатками
    low_stock_products = [p for p in products if p.quantity <= p.min_quantity]
    
    # Самые популярные товары (по движениям)
    from sqlalchemy import func
    popular = db.session.query(
        Product.name,
        func.sum(Movement.quantity).label('total_moved')
    ).join(Movement).filter(Movement.movement_type == 'ship').group_by(Product.id).order_by(func.sum(Movement.quantity).desc()).limit(5).all()
    
    return render_template('reports.html',
                         total_products=len(products),
                         total_cells=len(cells),
                         filled_cells=len([c for c in cells if not c.is_empty]),
                         total_value=total_value,
                         low_stock_products=low_stock_products,
                         popular_products=popular)

@app.route('/reports/export/excel')
@login_required
def export_excel():
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    
    wb = openpyxl.Workbook()
    
    # Лист с товарами
    ws_products = wb.active
    ws_products.title = "Товары"
    ws_products.append(["ID", "Штрихкод", "Наименование", "Количество", "Ед.изм", "Цена", "Сумма"])
    
    products = Product.query.all()
    for p in products:
        ws_products.append([p.id, p.barcode, p.name, p.quantity, p.unit, p.price, p.quantity * p.price])
    
    # Лист с ячейками
    ws_cells = wb.create_sheet("Ячейки")
    ws_cells.append(["Код", "Стеллаж", "Полка", "Ряд", "Статус", "Товар", "Количество"])
    
    cells = Cell.query.all()
    for c in cells:
        status = "Занято" if not c.is_empty else "Свободно"
        product_name = Product.query.get(c.current_product_id).name if c.current_product_id else "-"
        ws_cells.append([c.code, c.rack, c.shelf, c.row, status, product_name, c.current_quantity])
    
    # Сохраняем в буфер
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f'warehouse_report_{datetime.now().strftime("%Y%m%d")}.xlsx',
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

# ==================== ДОПОЛНИТЕЛЬНЫЙ МАРШРУТ ДЛЯ ГЕНЕРАЦИИ ШТРИХКОДОВ ====================

@app.route('/barcode/<string:barcode_value>')
@login_required
def show_barcode(barcode_value):
    img_data = generate_barcode_image(barcode_value)
    if img_data:
        return send_file(
            io.BytesIO(img_data),
            mimetype='image/png',
            as_attachment=False
        )
    return "Ошибка генерации", 400

# ==================== ЗАПУСК ====================
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        
        # Создаем тестовые данные, если их нет
        if User.query.count() == 0:
            admin = User(username='admin', password='admin123', role='admin')
            worker = User(username='worker', password='worker123', role='worker')
            db.session.add_all([admin, worker])
            db.session.commit()
            print("Созданы пользователи: admin/admin123, worker/worker123")
        
        if Cell.query.count() == 0:
            # Создаем тестовые ячейки
            racks = ['A', 'B', 'C']
            for rack in racks:
                for shelf in range(1, 4):
                    for row in range(1, 5):
                        code = f"{rack}-{shelf:02d}-{row:02d}"
                        cell = Cell(code=code, rack=rack, shelf=str(shelf), row=str(row))
                        db.session.add(cell)
            db.session.commit()
            print("Созданы тестовые ячейки")
        
        if Product.query.count() == 0:
            # Создаем тестовые товары
            test_products = [
                ("4601234567890", "Смартфон Galaxy S23", 15, "шт", 59999),
                ("4601234567891", "Ноутбук MacBook Air", 8, "шт", 89999),
                ("4601234567892", "Беспроводные наушники", 25, "шт", 4999),
                ("4601234567893", "Зарядное устройство", 50, "шт", 1299),
                ("4601234567894", "Чехол для телефона", 30, "шт", 999),
            ]
            for barcode, name, qty, unit, price in test_products:
                product = Product(barcode=barcode, name=name, quantity=qty, unit=unit, price=price, min_quantity=5)
                db.session.add(product)
            
            db.session.commit()
            print("Созданы тестовые товары")
    
    app.run(debug=True, host='0.0.0.0', port=5000)