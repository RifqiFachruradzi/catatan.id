"""Seed a demo group: PT Arunika Niaga Nusantara (parent, IT distribution &
services) and PT Arunika Logistik Indonesia (subsidiary, logistics), with two
years of realistic double-entry transactions, budgets, closings and Indonesian
tax configuration. All demo data is fictional."""
import calendar
import datetime as dt
import hashlib
import json
import os
import random
import secrets

from db import connect, init_schema, DB_PATH, DATA_DIR

TODAY = dt.date(2026, 12, 18)

FS_LINES = [
    ('cash', 'BS', 'CA', 'Kas dan Setara Kas', 'Cash and cash equivalents', 4, 10),
    ('ar', 'BS', 'CA', 'Piutang Usaha - Neto', 'Trade receivables - net', 5, 20),
    ('ar_related', 'BS', 'CA', 'Piutang Pihak Berelasi', 'Due from related parties', 13, 25),
    ('inventory', 'BS', 'CA', 'Persediaan', 'Inventories', 6, 30),
    ('prepaid_tax', 'BS', 'CA', 'Pajak Dibayar di Muka', 'Prepaid taxes', 9, 40),
    ('prepaid', 'BS', 'CA', 'Biaya Dibayar di Muka', 'Prepaid expenses', None, 50),
    ('fixed_assets', 'BS', 'NCA', 'Aset Tetap - Neto', 'Property and equipment - net', 7, 60),
    ('investments', 'BS', 'NCA', 'Investasi pada Entitas Anak', 'Investment in subsidiary', None, 70),
    ('deferred_tax_asset', 'BS', 'NCA', 'Aset Pajak Tangguhan', 'Deferred tax assets', 9, 80),
    ('ap', 'BS', 'CL', 'Utang Usaha', 'Trade payables', 8, 100),
    ('ap_related', 'BS', 'CL', 'Utang Pihak Berelasi', 'Due to related parties', 13, 105),
    ('tax_payable', 'BS', 'CL', 'Utang Pajak', 'Taxes payable', 9, 110),
    ('accrued', 'BS', 'CL', 'Beban Akrual', 'Accrued expenses', None, 120),
    ('other_cl', 'BS', 'CL', 'Liabilitas Jangka Pendek Lainnya', 'Other current liabilities', None, 125),
    ('st_loan', 'BS', 'CL', 'Utang Bank Jangka Pendek', 'Short-term bank loans', 14, 130),
    ('lt_loan', 'BS', 'NCL', 'Utang Bank Jangka Panjang', 'Long-term bank loans', 14, 200),
    ('employee_benefit', 'BS', 'NCL', 'Liabilitas Imbalan Kerja', 'Employee benefit liabilities', None, 210),
    ('share_capital', 'BS', 'EQ', 'Modal Saham', 'Share capital', None, 300),
    ('apic', 'BS', 'EQ', 'Tambahan Modal Disetor', 'Additional paid-in capital', None, 310),
    ('retained_earnings', 'BS', 'EQ', 'Saldo Laba', 'Retained earnings', None, 320),
    ('revenue', 'IS', 'REV', 'Pendapatan', 'Revenue', 10, 400),
    ('cogs', 'IS', 'COGS', 'Beban Pokok Pendapatan', 'Cost of goods sold', 11, 500),
    ('opex_selling', 'IS', 'OPEX', 'Beban Penjualan', 'Selling expenses', 12, 600),
    ('opex_ga', 'IS', 'OPEX', 'Beban Umum dan Administrasi', 'General & administrative expenses', 12, 610),
    ('other_income', 'IS', 'OI', 'Pendapatan Lain-lain', 'Other income', None, 700),
    ('other_expense', 'IS', 'OE', 'Beban Lain-lain', 'Other expenses', None, 800),
    ('income_tax', 'IS', 'TAX', 'Beban Pajak Penghasilan', 'Income tax expense', 9, 900),
]

# code, name, category, type, parent, header, normal, fs_line, cf_line, fiscal, related
H = True
COA = [
    ('1-0000', 'ASET', 'ASSET', 'GENERAL', None, H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1000', 'Aset Lancar', 'ASSET', 'GENERAL', '1-0000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1100', 'Kas dan Setara Kas', 'ASSET', 'GENERAL', '1-1000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1101', 'Kas Kecil', 'ASSET', 'CASH', '1-1100', 0, 'D', 'cash', 'CASH', 'DEDUCTIBLE', 0),
    ('1-1102', 'Bank BCA - Operasional', 'ASSET', 'BANK', '1-1100', 0, 'D', 'cash', 'CASH', 'DEDUCTIBLE', 0),
    ('1-1103', 'Bank Mandiri - Payroll', 'ASSET', 'BANK', '1-1100', 0, 'D', 'cash', 'CASH', 'DEDUCTIBLE', 0),
    ('1-1104', 'Bank BCA - USD', 'ASSET', 'BANK', '1-1100', 0, 'D', 'cash', 'CASH', 'DEDUCTIBLE', 0),
    ('1-1105', 'Deposito Berjangka (< 3 bulan)', 'ASSET', 'CASH_EQUIVALENT', '1-1100', 0, 'D', 'cash', 'CASH', 'DEDUCTIBLE', 0),
    ('1-1200', 'Piutang', 'ASSET', 'GENERAL', '1-1000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1201', 'Piutang Usaha - Pihak Ketiga', 'ASSET', 'AR', '1-1200', 0, 'D', 'ar', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1202', 'Cadangan Kerugian Penurunan Nilai', 'ASSET', 'ALLOWANCE', '1-1200', 0, 'C', 'ar', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1203', 'Piutang Pihak Berelasi', 'ASSET', 'IC_RECEIVABLE', '1-1200', 0, 'D', 'ar_related', 'OPERATING', 'DEDUCTIBLE', 1),
    ('1-1300', 'Persediaan', 'ASSET', 'GENERAL', '1-1000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1301', 'Persediaan Barang Dagang', 'ASSET', 'INVENTORY', '1-1300', 0, 'D', 'inventory', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1302', 'Persediaan Suku Cadang', 'ASSET', 'INVENTORY', '1-1300', 0, 'D', 'inventory', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1309', 'Penyisihan Penurunan Nilai Persediaan', 'ASSET', 'INVENTORY_ALLOWANCE', '1-1300', 0, 'C', 'inventory', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1400', 'Pajak Dibayar di Muka', 'ASSET', 'GENERAL', '1-1000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1401', 'PPN Masukan', 'ASSET', 'VAT_IN', '1-1400', 0, 'D', 'prepaid_tax', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1402', 'PPh Pasal 23 Dibayar di Muka', 'ASSET', 'PREPAID_TAX', '1-1400', 0, 'D', 'prepaid_tax', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1403', 'PPh Pasal 25 Dibayar di Muka', 'ASSET', 'PREPAID_TAX', '1-1400', 0, 'D', 'prepaid_tax', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1500', 'Biaya Dibayar di Muka', 'ASSET', 'GENERAL', '1-1000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-1501', 'Sewa Dibayar di Muka', 'ASSET', 'PREPAID', '1-1500', 0, 'D', 'prepaid', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-1502', 'Asuransi Dibayar di Muka', 'ASSET', 'PREPAID', '1-1500', 0, 'D', 'prepaid', 'OPERATING', 'DEDUCTIBLE', 0),
    ('1-2000', 'Aset Tidak Lancar', 'ASSET', 'GENERAL', '1-0000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-2100', 'Aset Tetap', 'ASSET', 'GENERAL', '1-2000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('1-2101', 'Tanah', 'ASSET', 'FIXED_ASSET', '1-2100', 0, 'D', 'fixed_assets', 'INVESTING', 'DEDUCTIBLE', 0),
    ('1-2102', 'Bangunan', 'ASSET', 'FIXED_ASSET', '1-2100', 0, 'D', 'fixed_assets', 'INVESTING', 'DEDUCTIBLE', 0),
    ('1-2103', 'Kendaraan', 'ASSET', 'FIXED_ASSET', '1-2100', 0, 'D', 'fixed_assets', 'INVESTING', 'DEDUCTIBLE', 0),
    ('1-2104', 'Peralatan Kantor & Komputer', 'ASSET', 'FIXED_ASSET', '1-2100', 0, 'D', 'fixed_assets', 'INVESTING', 'DEDUCTIBLE', 0),
    ('1-2111', 'Akumulasi Penyusutan - Bangunan', 'ASSET', 'ACCUM_DEPRECIATION', '1-2100', 0, 'C', 'fixed_assets', 'NONCASH', 'DEDUCTIBLE', 0),
    ('1-2112', 'Akumulasi Penyusutan - Kendaraan', 'ASSET', 'ACCUM_DEPRECIATION', '1-2100', 0, 'C', 'fixed_assets', 'NONCASH', 'DEDUCTIBLE', 0),
    ('1-2113', 'Akumulasi Penyusutan - Peralatan', 'ASSET', 'ACCUM_DEPRECIATION', '1-2100', 0, 'C', 'fixed_assets', 'NONCASH', 'DEDUCTIBLE', 0),
    ('1-2201', 'Investasi pada Entitas Anak', 'ASSET', 'INVESTMENT_SUBSIDIARY', '1-2000', 0, 'D', 'investments', 'INVESTING', 'DEDUCTIBLE', 1),
    ('1-2301', 'Aset Pajak Tangguhan', 'ASSET', 'DEFERRED_TAX', '1-2000', 0, 'D', 'deferred_tax_asset', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-0000', 'LIABILITAS', 'LIABILITY', 'GENERAL', None, H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('2-1000', 'Liabilitas Jangka Pendek', 'LIABILITY', 'GENERAL', '2-0000', H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('2-1101', 'Utang Usaha - Pihak Ketiga', 'LIABILITY', 'AP', '2-1000', 0, 'C', 'ap', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1102', 'Utang Pihak Berelasi', 'LIABILITY', 'IC_PAYABLE', '2-1000', 0, 'C', 'ap_related', 'OPERATING', 'DEDUCTIBLE', 1),
    ('2-1200', 'Utang Pajak', 'LIABILITY', 'GENERAL', '2-1000', H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('2-1201', 'PPN Keluaran', 'LIABILITY', 'VAT_OUT', '2-1200', 0, 'C', 'tax_payable', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1202', 'Utang PPN', 'LIABILITY', 'TAX_PAYABLE', '2-1200', 0, 'C', 'tax_payable', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1203', 'Utang PPh Pasal 21', 'LIABILITY', 'WHT_PPH21', '2-1200', 0, 'C', 'tax_payable', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1204', 'Utang PPh Pasal 23', 'LIABILITY', 'WHT_PPH23', '2-1200', 0, 'C', 'tax_payable', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1205', 'Utang PPh Pasal 4 ayat (2)', 'LIABILITY', 'WHT_PPH4_2', '2-1200', 0, 'C', 'tax_payable', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1206', 'Utang PPh Badan (Pasal 29)', 'LIABILITY', 'INCOME_TAX_PAYABLE', '2-1200', 0, 'C', 'tax_payable', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1301', 'Beban Akrual', 'LIABILITY', 'ACCRUED', '2-1000', 0, 'C', 'accrued', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1303', 'Utang Barang Diterima Belum Ditagih', 'LIABILITY', 'GRNI', '2-1000', 0, 'C', 'accrued', 'OPERATING', 'DEDUCTIBLE', 0),
    ('2-1302', 'Utang Dividen', 'LIABILITY', 'DIVIDEND_PAYABLE', '2-1000', 0, 'C', 'other_cl', 'FINANCING', 'DEDUCTIBLE', 0),
    ('2-1401', 'Utang Bank Jangka Pendek', 'LIABILITY', 'ST_LOAN', '2-1000', 0, 'C', 'st_loan', 'FINANCING', 'DEDUCTIBLE', 0),
    ('2-2000', 'Liabilitas Jangka Panjang', 'LIABILITY', 'GENERAL', '2-0000', H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('2-2101', 'Utang Bank Jangka Panjang', 'LIABILITY', 'LT_LOAN', '2-2000', 0, 'C', 'lt_loan', 'FINANCING', 'DEDUCTIBLE', 0),
    ('2-2201', 'Liabilitas Imbalan Kerja', 'LIABILITY', 'EMPLOYEE_BENEFIT', '2-2000', 0, 'C', 'employee_benefit', 'OPERATING', 'DEDUCTIBLE', 0),
    ('3-0000', 'EKUITAS', 'EQUITY', 'GENERAL', None, H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('3-1001', 'Modal Saham', 'EQUITY', 'SHARE_CAPITAL', '3-0000', 0, 'C', 'share_capital', 'FINANCING', 'DEDUCTIBLE', 0),
    ('3-2001', 'Tambahan Modal Disetor', 'EQUITY', 'APIC', '3-0000', 0, 'C', 'apic', 'FINANCING', 'DEDUCTIBLE', 0),
    ('3-3001', 'Saldo Laba', 'EQUITY', 'RETAINED_EARNINGS', '3-0000', 0, 'C', 'retained_earnings', 'FINANCING', 'DEDUCTIBLE', 0),
    ('4-0000', 'PENDAPATAN', 'REVENUE', 'GENERAL', None, H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('4-1001', 'Penjualan Barang', 'REVENUE', 'SALES', '4-0000', 0, 'C', 'revenue', 'NONE', 'DEDUCTIBLE', 0),
    ('4-1002', 'Pendapatan Jasa', 'REVENUE', 'SALES', '4-0000', 0, 'C', 'revenue', 'NONE', 'DEDUCTIBLE', 0),
    ('4-1003', 'Pendapatan Jasa - Pihak Berelasi', 'REVENUE', 'IC_REVENUE', '4-0000', 0, 'C', 'revenue', 'NONE', 'DEDUCTIBLE', 1),
    ('4-1101', 'Retur & Potongan Penjualan', 'REVENUE', 'SALES_RETURN', '4-0000', 0, 'D', 'revenue', 'NONE', 'DEDUCTIBLE', 0),
    ('5-0000', 'BEBAN POKOK PENDAPATAN', 'COGS', 'GENERAL', None, H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('5-1001', 'Harga Pokok Penjualan Barang', 'COGS', 'COGS', '5-0000', 0, 'D', 'cogs', 'NONE', 'DEDUCTIBLE', 0),
    ('5-1002', 'Beban Pokok Jasa', 'COGS', 'COGS', '5-0000', 0, 'D', 'cogs', 'NONE', 'DEDUCTIBLE', 0),
    ('5-1003', 'Kerugian Penurunan Nilai Persediaan', 'COGS', 'INVENTORY_WRITEDOWN', '5-0000', 0, 'D', 'cogs', 'NONE', 'TEMPORARY', 0),
    ('5-1004', 'Selisih Harga Pembelian', 'COGS', 'PURCHASE_VARIANCE', '5-0000', 0, 'D', 'cogs', 'NONE', 'DEDUCTIBLE', 0),
    ('6-0000', 'BEBAN USAHA', 'OPEX', 'GENERAL', None, H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('6-1000', 'Beban Penjualan', 'OPEX', 'GENERAL', '6-0000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('6-1001', 'Gaji Tenaga Penjualan', 'OPEX', 'SALARY', '6-1000', 0, 'D', 'opex_selling', 'NONE', 'DEDUCTIBLE', 0),
    ('6-1002', 'Iklan & Promosi', 'OPEX', 'GENERAL', '6-1000', 0, 'D', 'opex_selling', 'NONE', 'DEDUCTIBLE', 0),
    ('6-1003', 'Komisi Penjualan', 'OPEX', 'GENERAL', '6-1000', 0, 'D', 'opex_selling', 'NONE', 'DEDUCTIBLE', 0),
    ('6-1004', 'Beban Pengiriman', 'OPEX', 'GENERAL', '6-1000', 0, 'D', 'opex_selling', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2000', 'Beban Umum & Administrasi', 'OPEX', 'GENERAL', '6-0000', H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('6-2001', 'Gaji & Tunjangan Karyawan', 'OPEX', 'SALARY', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2002', 'Beban Sewa Kantor', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2003', 'Listrik, Air & Telekomunikasi', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2004', 'Beban Penyusutan Aset Tetap', 'OPEX', 'DEPRECIATION', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2005', 'Beban Asuransi', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2006', 'Jasa Profesional', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2007', 'Perlengkapan Kantor', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2008', 'Perjalanan Dinas', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 0),
    ('6-2009', 'Jamuan & Representasi', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'NON_DEDUCTIBLE', 0),
    ('6-2010', 'Sumbangan', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'NON_DEDUCTIBLE', 0),
    ('6-2011', 'Beban Imbalan Kerja', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'TEMPORARY', 0),
    ('6-2012', 'Beban Jasa - Pihak Berelasi', 'OPEX', 'IC_EXPENSE', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'DEDUCTIBLE', 1),
    ('6-2013', 'Beban Penurunan Nilai Piutang', 'OPEX', 'GENERAL', '6-2000', 0, 'D', 'opex_ga', 'NONE', 'TEMPORARY', 0),
    ('7-0000', 'PENDAPATAN LAIN-LAIN', 'OTHER_INCOME', 'GENERAL', None, H, 'C', None, 'NONE', 'DEDUCTIBLE', 0),
    ('7-1001', 'Pendapatan Bunga Deposito', 'OTHER_INCOME', 'INTEREST_INCOME', '7-0000', 0, 'C', 'other_income', 'NONE', 'FINAL_TAXED', 0),
    ('7-1002', 'Laba Selisih Kurs', 'OTHER_INCOME', 'FX_GAIN', '7-0000', 0, 'C', 'other_income', 'NONE', 'DEDUCTIBLE', 0),
    ('7-1003', 'Pendapatan Lain-lain', 'OTHER_INCOME', 'GENERAL', '7-0000', 0, 'C', 'other_income', 'NONE', 'DEDUCTIBLE', 0),
    ('7-1004', 'Laba Pelepasan Aset Tetap', 'OTHER_INCOME', 'GAIN_DISPOSAL', '7-0000', 0, 'C', 'other_income', 'NONE', 'DEDUCTIBLE', 0),
    ('8-0000', 'BEBAN LAIN-LAIN', 'OTHER_EXPENSE', 'GENERAL', None, H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('8-1001', 'Beban Bunga Bank', 'OTHER_EXPENSE', 'INTEREST_EXPENSE', '8-0000', 0, 'D', 'other_expense', 'NONE', 'DEDUCTIBLE', 0),
    ('8-1002', 'Beban Administrasi Bank', 'OTHER_EXPENSE', 'GENERAL', '8-0000', 0, 'D', 'other_expense', 'NONE', 'DEDUCTIBLE', 0),
    ('8-1003', 'Rugi Selisih Kurs', 'OTHER_EXPENSE', 'FX_LOSS', '8-0000', 0, 'D', 'other_expense', 'NONE', 'DEDUCTIBLE', 0),
    ('8-1004', 'Denda & Sanksi Pajak', 'OTHER_EXPENSE', 'GENERAL', '8-0000', 0, 'D', 'other_expense', 'NONE', 'NON_DEDUCTIBLE', 0),
    ('8-1005', 'Beban Pajak Final', 'OTHER_EXPENSE', 'GENERAL', '8-0000', 0, 'D', 'other_expense', 'NONE', 'NON_DEDUCTIBLE', 0),
    ('8-1006', 'Rugi Pelepasan Aset Tetap', 'OTHER_EXPENSE', 'LOSS_DISPOSAL', '8-0000', 0, 'D', 'other_expense', 'NONE', 'DEDUCTIBLE', 0),
    ('9-0000', 'BEBAN PAJAK PENGHASILAN', 'TAX_EXPENSE', 'GENERAL', None, H, 'D', None, 'NONE', 'DEDUCTIBLE', 0),
    ('9-1001', 'Beban Pajak Kini', 'TAX_EXPENSE', 'INCOME_TAX', '9-0000', 0, 'D', 'income_tax', 'NONE', 'NON_DEDUCTIBLE', 0),
    ('9-1002', 'Beban (Manfaat) Pajak Tangguhan', 'TAX_EXPENSE', 'INCOME_TAX', '9-0000', 0, 'D', 'income_tax', 'NONE', 'NON_DEDUCTIBLE', 0),
]

RATIOS = [
    ('gpm', 'Gross Profit Margin', 'gross_profit / revenue * 100', '%', 'HIGHER', 35, 25, 'Gross profit as % of revenue', 1),
    ('opm', 'Operating Profit Margin', 'operating_profit / revenue * 100', '%', 'HIGHER', 10, 5, 'Operating profit as % of revenue', 2),
    ('npm', 'Net Profit Margin', 'net_profit / revenue * 100', '%', 'HIGHER', 7, 3, 'Net profit after tax as % of revenue', 3),
    ('ebitda_margin', 'EBITDA Margin', 'ebitda / revenue * 100', '%', 'HIGHER', 12, 7, 'EBITDA as % of revenue', 4),
    ('current', 'Current Ratio', 'current_assets / current_liabilities', 'x', 'HIGHER', 1.5, 1.0, 'Short-term liquidity', 5),
    ('quick', 'Quick Ratio', '(current_assets - inventory) / current_liabilities', 'x', 'HIGHER', 1.0, 0.7, 'Liquidity excluding inventories', 6),
    ('der', 'Debt to Equity Ratio', 'total_liabilities / total_equity', 'x', 'LOWER', 1.0, 2.0, 'Leverage (lower is better)', 7),
    ('roa', 'Return on Assets (annualized)', 'net_profit * annual_factor / avg_total_assets * 100', '%', 'HIGHER', 8, 4, 'Annualized net profit / average total assets', 8),
    ('roe', 'Return on Equity (annualized)', 'net_profit * annual_factor / avg_equity * 100', '%', 'HIGHER', 15, 8, 'Annualized net profit / average equity', 9),
    ('ato', 'Asset Turnover (annualized)', 'revenue * annual_factor / avg_total_assets', 'x', 'HIGHER', 1.5, 1.0, 'Annualized revenue / average total assets', 10),
    ('cogs_ratio', 'COGS Ratio', 'cogs / revenue * 100', '%', 'LOWER', 62, 70, 'COGS as % of revenue (lower is better)', 11),
    ('opex_ratio', 'OPEX Ratio', 'opex / revenue * 100', '%', 'LOWER', 28, 35, 'Operating expenses as % of revenue (lower is better)', 12),
]


# code, name, kind, terms (days), credit limit (Rp), opening AR/AP share, collection factor
PARTNERS = {
    'ANN': [
        ('C001', 'PT Sinar Data Prima', 'CUSTOMER', 30, 4_000_000_000, 0.16, 1.3),
        ('C002', 'PT Mitra Solusi Kencana', 'CUSTOMER', 30, 3_500_000_000, 0.13, 1.3),
        ('C003', 'CV Teknika Jaya', 'CUSTOMER', 30, 1_500_000_000, 0.08, 1.3),
        ('C004', 'PT Bumi Digital Persada', 'CUSTOMER', 45, 3_500_000_000, 0.13, 1.15),
        ('C005', 'PT Cakra Retail Indonesia', 'CUSTOMER', 30, 3_000_000_000, 0.12, 1.3),
        ('C006', 'PT Delta Infra Mandiri', 'CUSTOMER', 45, 3_000_000_000, 0.15, 0.36),
        ('C007', 'PT Wahana Edukasi Nusantara', 'CUSTOMER', 30, 2_500_000_000, 0.10, 1.3),
        ('C008', 'Dinas Kominfo (via e-Katalog)', 'CUSTOMER', 60, 0, 0.13, 0.6),
        ('S001', 'PT Global Komputindo Distribusi', 'SUPPLIER', 30, 0, 0.45, 1.0),
        ('S002', 'PT Metro Elektronik Supply', 'SUPPLIER', 45, 0, 0.35, 0.95),
        ('S003', 'PT Andalan Network Solutions', 'SUPPLIER', 30, 0, 0.20, 1.05),
    ],
    'ALI': [
        ('C001', 'PT Sentra Retail Logistik', 'CUSTOMER', 30, 600_000_000, 0.30, 1.05),
        ('C002', 'PT Agro Makmur Sejahtera', 'CUSTOMER', 45, 500_000_000, 0.25, 0.85),
        ('C003', 'PT Fajar Consumer Goods', 'CUSTOMER', 30, 500_000_000, 0.25, 1.05),
        ('C004', 'PT Nusa Farmasi', 'CUSTOMER', 30, 400_000_000, 0.20, 1.05),
        ('S001', 'PT Trans Jaya Logistik', 'SUPPLIER', 30, 0, 1.0, 1.0),
    ],
}

# code, name, asset acct, accum acct, acquired, cost (Rp), life (months), method, opening accum, fiscal group,
# fiscal method, cost center, branch
ASSETS = {
    'ANN': [
        ('FA-0001', 'Tanah kantor pusat Jakarta', '1-2101', None, '2018-03-01', 4_000_000_000, 0, 'NONE', 0, 'NONE', 'SL', 'CC-FIN', 'JKT'),
        ('FA-0002', 'Gedung kantor pusat Jakarta', '1-2102', '1-2111', '2020-01-01', 6_000_000_000, 240, 'SL', 1_500_000_000, 'BP', 'SL', 'CC-FIN', 'JKT'),
        ('FA-0003', 'Toyota Innova Zenix (3 unit)', '1-2103', '1-2112', '2022-01-01', 1_080_000_000, 96, 'SL', 405_000_000, 'K2', 'SL', 'CC-SLS', 'JKT'),
        ('FA-0004', 'Mitsubishi L300 box (2 unit)', '1-2103', '1-2112', '2022-01-01', 720_000_000, 96, 'SL', 270_000_000, 'K2', 'SL', 'CC-OPS', 'JKT'),
        ('FA-0005', 'Server & storage data center', '1-2104', '1-2113', '2023-01-01', 700_000_000, 48, 'SL', 350_000_000, 'K1', 'SL', 'CC-IT', 'JKT'),
        ('FA-0006', 'Laptop & PC kantor (60 unit)', '1-2104', '1-2113', '2023-01-01', 500_000_000, 48, 'SL', 250_000_000, 'K1', 'SL', 'CC-IT', 'JKT'),
        ('FA-0007', 'Kendaraan operasional (2 unit)', '1-2103', '1-2112', '2025-06-10', 650_000_000, 96, 'SL', 0, 'K2', 'SL', 'CC-OPS', 'JKT'),
        ('FA-0008', 'Server & laptop tambahan', '1-2104', '1-2113', '2025-09-10', 420_000_000, 48, 'SL', 0, 'K1', 'DDB', 'CC-IT', 'JKT'),
        ('FA-0009', 'Perangkat jaringan kantor', '1-2104', '1-2113', '2026-02-10', 380_000_000, 48, 'SL', 0, 'K1', 'SL', 'CC-IT', 'JKT'),
        ('FA-0010', 'Renovasi gedung kantor Surabaya', '1-2102', '1-2111', '2026-08-10', 900_000_000, 120, 'SL', 0, 'BP', 'SL', 'CC-FIN', 'SBY'),
    ],
    'ALI': [
        ('FA-0001', 'Armada truk Hino (6 unit)', '1-2103', '1-2112', '2023-01-01', 2_400_000_000, 96, 'SL', 600_000_000, 'K2', 'SL', 'CC-OPS', 'SBY'),
        ('FA-0002', 'Forklift & peralatan gudang', '1-2104', '1-2113', '2023-01-01', 300_000_000, 48, 'SL', 150_000_000, 'K1', 'SL', 'CC-OPS', 'SBY'),
        ('FA-0003', 'Truk box Isuzu Elf', '1-2103', '1-2112', '2025-10-14', 480_000_000, 96, 'SL', 0, 'K2', 'SL', 'CC-OPS', 'SBY'),
    ],
}


# code, name, unit, category, inventory acct, unit cost (Rp), opening qty, supplier, demand weight (share of goods sales)
ITEMS = {
    'ANN': [
        ('LPT-BIZ14', 'Laptop bisnis 14" Core i5 16GB', 'UNIT', 'Komputer', '1-1301', 11_500_000, 90, 'S001', 0.20),
        ('LPT-PRO16', 'Laptop profesional 16" Core i7 32GB', 'UNIT', 'Komputer', '1-1301', 21_000_000, 45, 'S001', 0.12),
        ('DTP-AIO24', 'PC All-in-One 24" Core i5', 'UNIT', 'Komputer', '1-1301', 12_800_000, 60, 'S001', 0.08),
        ('MON-27', 'Monitor 27" QHD IPS', 'UNIT', 'Komputer', '1-1301', 4_100_000, 200, 'S001', 0.08),
        ('LPT-OLD13', 'Laptop 13" generasi lama (discontinued)', 'UNIT', 'Komputer', '1-1301', 9_000_000, 40, None, 0),
        ('SRV-R2U', 'Server rack 2U dual Xeon', 'UNIT', 'Server & storage', '1-1301', 145_000_000, 8, 'S002', 0.14),
        ('STG-NAS8', 'NAS storage 8-bay 64TB', 'UNIT', 'Server & storage', '1-1301', 58_000_000, 12, 'S002', 0.07),
        ('UPS-3K', 'UPS online 3 kVA', 'UNIT', 'Server & storage', '1-1301', 16_000_000, 40, 'S002', 0.08),
        ('NET-SW48', 'Switch managed 48-port PoE', 'UNIT', 'Jaringan', '1-1301', 24_000_000, 30, 'S003', 0.09),
        ('NET-FW1', 'Firewall appliance next-gen', 'UNIT', 'Jaringan', '1-1301', 38_000_000, 15, 'S003', 0.07),
        ('NET-AP6', 'Access point Wi-Fi 6 enterprise', 'UNIT', 'Jaringan', '1-1301', 3_200_000, 150, 'S003', 0.07),
        ('SP-SSD1T', 'SSD NVMe 1TB (suku cadang)', 'PCS', 'Suku cadang', '1-1302', 1_450_000, 120, 'S002', 0),
        ('SP-RAM16', 'RAM DDR5 16GB (suku cadang)', 'PCS', 'Suku cadang', '1-1302', 950_000, 150, 'S002', 0),
        ('SP-PSU', 'Power supply server (suku cadang)', 'PCS', 'Suku cadang', '1-1302', 1_200_000, 28, 'S002', 0),
    ],
    'ALI': [
        ('SP-BAN', 'Ban truk 10.00-20', 'PCS', 'Suku cadang armada', '1-1302', 4_500_000, 24, None, 0),
        ('SP-OLI', 'Oli mesin diesel', 'LTR', 'Suku cadang armada', '1-1302', 85_000, 300, None, 0),
        ('SP-FLT', 'Filter set (oli, solar, udara)', 'SET', 'Suku cadang armada', '1-1302', 650_000, 25, None, 0),
    ],
}


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return h, salt


class Gen:
    def __init__(self, conn, cid, users, seed):
        self.conn, self.cid, self.users = conn, cid, users
        self.r = random.Random(seed)
        self.acc = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM accounts WHERE company_id=?", (cid,))}
        self.bal = {}
        for r in conn.execute("SELECT code, opening_balance, normal_balance FROM accounts WHERE company_id=?", (cid,)):
            self.bal[r['code']] = r['opening_balance'] if r['normal_balance'] == 'D' else -r['opening_balance']
        self.cc = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM cost_centers WHERE company_id=?", (cid,))}
        self.br = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM branches WHERE company_id=?", (cid,))}
        self.seq = {}
        self.month_is = {}
        self.r2 = random.Random(seed * 7 + 1)
        info = conn.execute("SELECT code, account_type, currency FROM accounts WHERE company_id=?", (cid,)).fetchall()
        self.atype = {r['code']: r['account_type'] for r in info}
        self.acur = {r['code']: r['currency'] for r in info}
        self.code_of = {v: k for k, v in self.acc.items()}
        self.partner = {r['code']: dict(r) for r in conn.execute("SELECT * FROM partners WHERE company_id=?", (cid,))}
        self.pid_by_name = {p['name']: p['id'] for p in self.partner.values()}
        self.pbal = {}   # partner code -> debit-positive balance on its control account (rupiah minor units)
        for r in conn.execute("SELECT p.code, SUM(o.amount) v FROM partner_openings o JOIN partners p ON p.id=o.partner_id "
                              "WHERE o.company_id=? GROUP BY p.code", (cid,)):
            self.pbal[r['code']] = r['v']
        self.fcbal = {}  # FC account code -> FC balance (minor units)
        self.item = {r['code']: dict(r) for r in conn.execute("SELECT * FROM items WHERE company_id=?", (cid,))}
        self.item_by_id = {v['id']: k for k, v in self.item.items()}
        # item code -> [qty, value sen]: posted movements + pending issues (the app's "available" basis)
        self.stock = {k: [v['opening_qty'], v['opening_value']] for k, v in self.item.items()}
        self.wh = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM warehouses WHERE company_id=?", (cid,))}
        self.wh_default = conn.execute("SELECT code FROM warehouses WHERE company_id=? AND is_default=1", (cid,)).fetchone()[0]
        self.whq = {(k, self.wh_default): v['opening_qty'] for k, v in self.item.items()}
        # open receivable documents per customer: [journal id or None (opening), date, remaining sen]
        self.open_inv = {}
        for r in conn.execute("SELECT p.code, o.doc_date, o.amount FROM partner_openings o JOIN partners p ON p.id=o.partner_id "
                              "WHERE o.company_id=? AND p.kind='CUSTOMER' ORDER BY o.due_date", (cid,)):
            self.open_inv.setdefault(r['code'], []).append([None, r['doc_date'], r['amount']])
        self.disputed = {}

    def issue_cost(self, icode, q):
        """Moving-average cost (sen) of issuing q units now - the app's formula."""
        from inventory import issue_cost
        qty, val = self.stock[icode]
        return issue_cost(val, qty, q)

    def avail(self, icode, wh=None):
        if wh:
            return self.whq.get((icode, wh), 0)
        return self.stock[icode][0]

    def purchase_order(self, po_date, sup, lines, wh='WH-JKT'):
        """Approved PO; lines: [(item code, qty, price sen)]. Returns {item code: (po_line_id, qty, price)}."""
        key = f"PO-{po_date.year}{po_date.month:02d}"
        self.seq[key] = self.seq.get(key, 0) + 1
        number = f"{key}-{self.seq[key]:04d}"
        ds = po_date.isoformat()
        po_id = self.conn.execute(
            "INSERT INTO purchase_orders(company_id, number, date, partner_id, warehouse_id, branch_id, expected_date, vat_code, "
            "status, created_by, created_at, approved_by, approved_at) VALUES (?,?,?,?,?,?,?,?, 'APPROVED', ?,?,?,?)",
            (self.cid, number, ds, self.partner[sup]['id'], self.wh[wh], self.br.get('JKT'),
             (po_date + dt.timedelta(days=6)).isoformat(), 'PPN-M-12', self.users['akuntan'], f"{ds} 09:00:00",
             self.users['approver'], f"{ds} 14:00:00")).lastrowid
        out = {}
        for n, (icode, q, price) in enumerate(lines, 1):
            lid = self.conn.execute("INSERT INTO po_lines(po_id, line_no, item_id, qty, price) VALUES (?,?,?,?,?)",
                                    (po_id, n, self.item[icode]['id'], q, price)).lastrowid
            out[icode] = (lid, q, price)
        return number, out

    def nrv(self, day):
        """Year-end / half-year NRV review: the app's calculation, booked as an adjusting entry."""
        from inventory import nrv_review
        rv = nrv_review(self.conn, self.cid, day.isoformat())
        adj = rv['adjustment']
        if not adj:
            return
        a, e = rv['allowance_account']['code'], rv['expense_account']['code']
        lines = ([(e, adj / 100, 0, 'CC-OPS', 'Kerugian penurunan nilai persediaan'), (a, 0, adj / 100, None, 'Penyisihan NRV')] if adj > 0
                 else [(a, -adj / 100, 0, None, 'Pemulihan penyisihan NRV'), (e, 0, -adj / 100, 'CC-OPS', 'Pemulihan penurunan nilai persediaan')])
        jid = self.post(day, 'AJ', f"Penyesuaian penyisihan penurunan nilai persediaan ke NRV per {day.isoformat()} "
                        f"(penyisihan {rv['current_allowance']/100:,.0f} -> {rv['target_allowance']/100:,.0f})", lines,
                        ref=f'NRV-{day.isoformat()}')
        self.conn.execute("INSERT INTO nrv_reviews(company_id, as_of, journal_id, target, details, created_by, created_at) "
                          "VALUES (?,?,?,?,?,?,?)", (self.cid, day.isoformat(), jid, rv['target_allowance'],
                                                     json.dumps([{k: x[k] for k in ('code', 'qty', 'cost', 'est_price', 'nrv', 'writedown')}
                                                                 for x in rv['items'] if x['writedown']]),
                                                     self.users['akuntan'], f"{day.isoformat()} 17:30:00"))

    def po_match(self, jid, kind, rows_):
        for lid, q, amt, price in rows_:
            self.conn.execute("INSERT INTO po_matches(po_line_id, journal_id, kind, qty, amount, price) VALUES (?,?,?,?,?,?)",
                              (lid, jid, kind, q, amt, price))

    def _track_ar(self, pcode, jid, date, amt, applies):
        lst = self.open_inv.setdefault(pcode, [])
        if applies:
            doc = next(x for x in lst if x[0] == applies)
            assert -amt <= doc[2], ('over-application', pcode, applies)
            doc[2] += amt
            return
        if amt > 0:
            lst.append([jid, date, amt])
            return
        left = -amt
        for doc in lst:
            if left <= 0:
                break
            take = min(left, max(doc[2], 0))
            doc[2] -= take
            left -= take

    def pb(self, pcode):  # rupiah owed (AR positive) / owing (AP positive)
        v = self.pbal.get(pcode, 0) / 100
        return v if self.partner[pcode]['kind'] == 'CUSTOMER' else -v

    def b(self, code):  # debit-positive balance in rupiah
        return self.bal.get(code, 0) / 100

    def post(self, date, jtype, desc, lines, branch='JKT', status='POSTED', ref=None, cp=None, currency='IDR',
             rate=1.0, fc=None, partner=None):
        lines = [(c, round(d * 100), round(cr * 100), cc, ld, ex) for c, d, cr, cc, ld, ex in
                 [(tuple(l) + (None, None, None))[:6] for l in lines] if d or cr]
        td, tc = sum(l[1] for l in lines), sum(l[2] for l in lines)
        diff = td - tc
        if diff:  # absorb rounding into the last line
            c, d, cr, cc, ld, ex = lines[-1]
            assert not (ex or {}).get('item'), ('rounding would change an item line', desc)
            lines[-1] = (c, d - diff if d else d, cr + diff if cr else cr, cc, ld, ex)
        assert sum(l[1] for l in lines) == sum(l[2] for l in lines), (desc, lines)
        ds = date.isoformat()
        key = f"{jtype}-{date.year}{date.month:02d}"
        self.seq[key] = self.seq.get(key, 0) + 1
        number = f"{key}-{self.seq[key]:04d}"
        acct, appr = self.users['akuntan'], self.users['approver']
        posted = status == 'POSTED'
        p = self.partner.get(partner) if partner else None
        if p is None and cp in self.pid_by_name:
            p = next(x for x in self.partner.values() if x['name'] == cp)
        if p:
            cp = cp or p['name']
        due = None
        if p and any((self.atype.get(c) == 'AR' and d) or (self.atype.get(c) == 'AP' and cr) for c, d, cr, _, _, _ in lines):
            due = (date + dt.timedelta(days=p['terms_days'])).isoformat()
        cur = self.conn.execute(
            "INSERT INTO journals(company_id,branch_id,number,date,journal_type,description,reference,counterparty,currency,"
            "rate,status,total,created_by,created_at,submitted_by,submitted_at,approved_by,posted_at,partner_id,due_date) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.cid, self.br.get(branch), number, ds, jtype, desc, ref, cp, currency, rate, status, td, acct,
             f"{ds} 09:15:00", acct if status in ('SUBMITTED', 'POSTED') else None,
             f"{ds} 10:00:00" if status in ('SUBMITTED', 'POSTED') else None, appr if posted else None,
             f"{ds} 16:30:00" if posted else None, p['id'] if p else None, due))
        jid = cur.lastrowid
        for n, (c, d, cr, cc, ld, ex) in enumerate(lines, 1):
            ex = ex or {}
            icode = ex.get('item')
            it = self.item[icode] if icode else None
            qty = None
            if it:
                qty = abs(ex.get('qty') or 0) * (1 if d else -1)
            assert self.atype.get(c) != 'INVENTORY' or it, ('inventory line without item', desc)
            dfc, cfc = d, cr
            if fc and c in fc:
                dfc, cfc = (round(fc[c] * 100), 0) if d else (0, round(fc[c] * 100))
            elif currency != 'IDR':
                dfc, cfc = round(d / rate), round(cr / rate)
            ctrl = self.atype.get(c) in ('AR', 'AP')
            assert not ctrl or p or jtype in ('CL', 'EL'), (desc, c)
            assert self.acur.get(c, 'IDR') in ('IDR', currency) or jtype == 'RV', (desc, c)
            self.conn.execute(
                "INSERT INTO journal_lines(journal_id,line_no,account_id,cost_center_id,description,debit,credit,debit_fc,credit_fc,"
                "partner_id,item_id,qty,applies_to,warehouse_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (jid, n, self.acc[c], self.cc.get(cc), ld, d, cr, dfc, cfc, p['id'] if (p and ctrl) else None,
                 it['id'] if it else None, qty, ex.get('applies'),
                 self.wh[ex.get('wh') or self.wh_default] if it and self.atype.get(c) == 'INVENTORY' else None))
            if it and self.atype.get(c) == 'INVENTORY' and (posted or cr):
                st = self.stock[icode]
                st[0] = round(st[0] + qty, 3)
                st[1] += d - cr
                assert st[0] >= -1e-9, ('negative stock', icode, desc)
                wk = (icode, ex.get('wh') or self.wh_default)
                self.whq[wk] = round(self.whq.get(wk, 0) + qty, 3)
                assert self.whq[wk] >= -1e-9, ('negative stock in warehouse', wk, desc)
            if posted and ctrl and self.atype.get(c) == 'AR':
                self._track_ar(p['code'], jid, ds, d - cr, ex.get('applies'))
            if posted:
                self.bal[c] = self.bal.get(c, 0) + d - cr
                if ctrl:
                    self.pbal[p['code']] = self.pbal.get(p['code'], 0) + d - cr
                if self.acur.get(c, 'IDR') != 'IDR' and currency == self.acur[c]:
                    self.fcbal[c] = self.fcbal.get(c, 0) + dfc - cfc
        self.conn.execute("INSERT INTO audit_log(ts,user_id,company_id,action,entity,entity_id,details) VALUES (?,?,?,?,?,?,?)",
                          (f"{ds} 09:15:00", acct, self.cid, 'CREATE', 'journal', str(jid), json.dumps({'number': number, 'total': td})))
        if status in ('SUBMITTED', 'POSTED'):
            self.conn.execute("INSERT INTO audit_log(ts,user_id,company_id,action,entity,entity_id) VALUES (?,?,?,?,?,?)",
                              (f"{ds} 10:00:00", acct, self.cid, 'SUBMIT', 'journal', str(jid)))
        if posted:
            self.conn.execute("INSERT INTO audit_log(ts,user_id,company_id,action,entity,entity_id) VALUES (?,?,?,?,?,?)",
                              (f"{ds} 16:30:00", appr, self.cid, 'APPROVE_POST', 'journal', str(jid)))
            ym = (date.year, date.month)
            m = self.month_is.setdefault(ym, {})
            for c, d, cr, cc, ld, _ex in lines:
                if c[0] in '456789':
                    m[c] = m.get(c, 0) + d - cr
        return jid

    def depreciate(self, day):
        """Monthly depreciation from the asset register (same calculation as the app's run)."""
        from assets import _due
        y, m = day.year, day.month
        due = _due(self.conn, self.cid, f"{y:04d}-{m:02d}")
        if not due:
            return
        dr, cr = {}, {}
        for d_ in due:
            a = d_['asset']
            k = (a['expense_account_code'], a['cost_center_code'])
            dr[k] = dr.get(k, 0) + d_['amount']
            cr[a['accum_account_code']] = cr.get(a['accum_account_code'], 0) + d_['amount']
        lines = [(e, v / 100, 0, cc, 'Beban penyusutan') for (e, cc), v in sorted(dr.items(), key=lambda x: (x[0][0], x[0][1] or ''))]
        lines += [(a, 0, v / 100, None, 'Akumulasi penyusutan') for a, v in sorted(cr.items())]
        jid = self.post(day, 'FA', f"Penyusutan aset tetap periode {y}-{m:02d} ({len(due)} aset, dari register)", lines,
                        ref=f"DEPR-{y}-{m:02d}")
        for d_ in due:
            self.conn.execute("INSERT INTO depreciation_entries(asset_id,journal_id,year,month,amount,kind) VALUES (?,?,?,?,?,'RUN')",
                              (d_['asset']['id'], jid, y, m, d_['amount']))
        self.conn.execute("INSERT INTO depreciation_runs(company_id,year,month,journal_id,created_by,created_at) VALUES (?,?,?,?,?,?)",
                          (self.cid, y, m, jid, self.users['akuntan'], f"{day.isoformat()} 17:00:00"))

    def link_acquisition(self, asset_code, jid):
        self.conn.execute("UPDATE fixed_assets SET acquisition_journal_id=? WHERE company_id=? AND code=?", (jid, self.cid, asset_code))

    def revalue(self, day, rates):
        """Month-end revaluation of FC accounts at the closing rate."""
        for code, cur in self.acur.items():
            if cur == 'IDR' or code not in self.fcbal and not self.bal.get(code):
                continue
            rate = rates[cur]
            diff = round(self.fcbal.get(code, 0) * rate) - self.bal.get(code, 0)
            self.conn.execute("INSERT OR REPLACE INTO fx_rates(currency,date,rate,source) VALUES (?,?,?,'BI JISDOR (demo)')",
                              (cur, day.isoformat(), rate))
            if not diff:
                continue
            desc = f"Revaluasi {cur} {self.fcbal.get(code, 0)/100:,.2f} @ {rate:,.2f}"
            if diff > 0:
                lines = [(code, diff / 100, 0, None, desc), ('7-1002', 0, diff / 100, None, 'Laba selisih kurs belum terealisasi')]
            else:
                lines = [('8-1003', -diff / 100, 0, None, 'Rugi selisih kurs belum terealisasi'), (code, 0, -diff / 100, None, desc)]
            self.post(day, 'RV', f"Revaluasi akun valas per {day.isoformat()} (kurs penutup: {cur} {rate:,.2f})", lines,
                      ref=f"FXREV-{day.isoformat()}")

    def flush_sequences(self):
        for k, v in self.seq.items():
            self.conn.execute("INSERT OR REPLACE INTO sequences(company_id,prefix,value) VALUES (?,?,?)", (self.cid, k, v))

    def month_pbt_fiscal(self, ym):
        """PBT and fiscal adjustments of a month (rupiah) for tax accrual."""
        m = self.month_is.get(ym, {})
        pbt = -sum(v for c, v in m.items() if c[0] in '45678') / 100
        nd = sum(v for c, v in m.items() if c in ('6-2009', '6-2010', '8-1004', '8-1005', '6-2011', '6-2013')) / 100
        final_inc = -m.get('7-1001', 0) / 100
        return pbt, nd, final_inc


def rnd(x, unit=1000):
    return round(x / unit) * unit


def season(m):
    return {1: 0.86, 2: 0.9, 3: 1.08, 4: 0.97, 5: 0.98, 6: 1.02, 7: 0.97, 8: 1.0, 9: 1.03, 10: 1.05, 11: 1.07, 12: 1.17}[m]


def mdays(y, m):
    return calendar.monthrange(y, m)[1]


def usd_rates():
    """Deterministic month-end USD/IDR closing rates (demo, not market data)."""
    rr, rate, out = random.Random(99), 16180.0, {}
    y, m = 2025, 1
    while (y, m) <= (TODAY.year, TODAY.month):
        rate = min(16850, max(15850, rate * (1 + rr.uniform(-0.011, 0.012))))
        out[(y, m)] = round(rate, 2)
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def collect(g, day, pcodes, base_rate, desc, wht_total=0, bank='1-1102', wht_acct='1-1402'):
    """One receipt per customer: a share of what the customer owes, with PPh 23 withheld pro rata."""
    plan = []
    for pc in pcodes:
        bal = g.pb(pc)
        if bal <= 0:
            continue
        f = [x for x in PARTNERS[g.company_code] if x[0] == pc][0][6]
        plan.append((pc, rnd(bal * min(0.97, base_rate * f * g.r2.uniform(0.95, 1.05)))))
    tot = sum(v for _, v in plan) or 1
    for i, (pc, col) in enumerate(plan):
        if col <= 0:
            continue
        w = rnd(wht_total * col / tot) if wht_total else 0
        ar_lines = [('1-1201', 0, col)]
        disp = g.disputed.get(pc)
        if disp:
            # the customer disputes one invoice: it pays the others, matched invoice by invoice
            held = next((d_[2] for d_ in g.open_inv.get(pc, []) if d_[0] == disp), 0)
            col = min(col, rnd(g.pb(pc) - held / 100))
            if col <= 0:
                continue
            w = min(w, rnd(col * 0.02))
            ar_lines, left = [], round(col * 100)
            for doc in g.open_inv.get(pc, []):
                if left <= 0:
                    break
                if doc[0] == disp or doc[2] <= 0:
                    continue
                take = min(left, doc[2])
                ar_lines.append(('1-1201', 0, take / 100, None, f'Pelunasan {doc[1]}' if doc[0] else 'Pelunasan saldo awal',
                                 {'applies': doc[0]} if doc[0] else None))
                left -= take
            if left > 0:
                ar_lines.append(('1-1201', 0, left / 100))
        lines = [(bank, col - w, 0)] + ([(wht_acct, w, 0, None, 'PPh 23 dipotong pelanggan')] if w else []) + ar_lines
        g.post(day + dt.timedelta(days=i % 4), 'CR', f"{desc} {g.partner[pc]['name']}", lines, partner=pc,
               ref=f"RCV/{day.year}/{day.month:02d}/{pc}")


def pay_suppliers(g, day, pcodes, base_rate, desc, bank='1-1102'):
    for i, pc in enumerate(pcodes):
        bal = g.pb(pc)
        if bal <= 0:
            continue
        f = [x for x in PARTNERS[g.company_code] if x[0] == pc][0][6]
        pay = rnd(bal * min(0.97, base_rate * f))
        if pay > 0:
            g.post(day + dt.timedelta(days=i % 3), 'CD', f"{desc} {g.partner[pc]['name']}", [('2-1101', pay, 0), (bank, 0, pay)],
                   partner=pc, ref=f"PAY/{day.year}/{day.month:02d}/{pc}")


def gen_parent(g):
    r = g.r
    rates = usd_rates()
    cust_codes = [x[0] for x in PARTNERS['ANN'] if x[2] == 'CUSTOMER']
    sup_codes = [x[0] for x in PARTNERS['ANN'] if x[2] == 'SUPPLIER']
    customers = ['PT Sinar Data Prima', 'PT Mitra Solusi Kencana', 'CV Teknika Jaya', 'PT Bumi Digital Persada',
                 'PT Cakra Retail Indonesia', 'PT Delta Infra Mandiri', 'PT Wahana Edukasi Nusantara', 'Dinas Kominfo (via e-Katalog)']
    suppliers = ['PT Global Komputindo Distribusi', 'PT Metro Elektronik Supply', 'PT Andalan Network Solutions']
    lt_loan = 6_500_000_000
    month_idx = 0
    y, m = 2025, 1
    while (y, m) <= (TODAY.year, TODAY.month):
        last = dt.date(y, m, mdays(y, m))
        cutoff = TODAY if (y, m) == (TODAY.year, TODAY.month) else last
        in_dec26 = (y, m) == (TODAY.year, TODAY.month)

        def D(day):
            return dt.date(y, m, min(day, mdays(y, m)))

        def ok(day):
            return D(day) <= cutoff
        growth = (1.0115 ** month_idx)
        base = 7_400_000_000 * growth * season(m)
        # opening/periodic settlements
        if (y, m) == (2025, 1):
            g.post(D(10), 'TX', 'Setor PPh 21 & 23 masa Desember 2024', [('2-1203', 95_000_000, 0), ('2-1204', 18_000_000, 0), ('1-1102', 0, 113_000_000)])
            g.post(D(15), 'TX', 'Setor PPN masa Desember 2024', [('2-1202', 180_000_000, 0), ('1-1102', 0, 180_000_000)])
            g.post(D(20), 'CD', 'Pembayaran beban akrual Desember 2024', [('2-1301', 240_000_000, 0), ('1-1102', 0, 240_000_000)])
        else:
            if ok(10):
                p21, p23, p42 = -g.b('2-1203'), -g.b('2-1204'), -g.b('2-1205')
                lines = [(c, v, 0) for c, v in (('2-1203', p21), ('2-1204', p23), ('2-1205', p42)) if v > 0]
                if lines:
                    g.post(D(10), 'TX', f'Setor PPh 21/23/4(2) masa {m - 1 if m > 1 else 12:02d}', lines + [('1-1102', 0, sum(l[1] for l in lines))])
            if ok(15) and -g.b('2-1202') > 0:
                v = -g.b('2-1202')
                g.post(D(15), 'TX', 'Setor PPN kurang bayar masa sebelumnya', [('2-1202', v, 0), ('1-1102', 0, v)])
        if ok(15):
            p25 = 150_000_000 if y == 2025 else 185_000_000
            g.post(D(15), 'TX', f'Angsuran PPh Pasal 25 masa {m:02d}/{y}', [('1-1403', p25, 0), ('1-1102', 0, p25)])
        if (m == 4) and ok(28):
            v = -g.b('2-1206')
            if v > 0:
                g.post(D(28), 'TX', f'Pelunasan PPh Badan Pasal 29 tahun pajak {y - 1}', [('2-1206', v, 0), ('1-1102', 0, v)])
        # collections from customers (AR), one receipt per customer
        if ok(18):
            rate_c = r.uniform(0.64, 0.70)
            w23 = rnd(base * 0.15 * 0.02 * 0.9)
            collect(g, D(15), cust_codes, rate_c, 'Penerimaan pelunasan piutang', w23)
        # goods: purchases restock each supplier's items up to ~1.5 months of demand, sales draw from stock at
        # moving-average cost. Both run in date order so costs equal what the app computes.
        price_idx = 1.003 ** month_idx
        goods_month = base * 0.85
        events = []
        n_inv = 6
        weights = [r.uniform(0.7, 1.3) for _ in range(n_inv)]
        tw = sum(weights)
        for i in range(n_inv):
            day = 3 + i * 4 + r.randint(0, 2)
            events.append((day, 1, 'sale', i, weights[i] / tw))
        for i, day in enumerate((5, 14, 23)):
            events.append((day, 0, 'po', i, None))
        events.append((1, 0, 'transfer', 0, None))
        events.append((19, 1, 'clearance', 0, None))
        events.append((12, 0, 'spare_po', 0, None))
        events.append((27, 2, 'spare_use', 0, None))
        goods_items = [it for it in ITEMS['ANN'] if it[4] == '1-1301']
        for day, _o, kind, i, share in sorted(events):
            if not ok(day) and not (kind == 'po' and ok(day - 6)):
                continue
            if kind == 'po':
                # purchase order (6 days before), goods receipt into Jakarta, supplier invoice 4 days later
                sup = sup_codes[i]
                order = []
                for it in goods_items:
                    if it[7] != sup:
                        continue
                    price = round(it[5] / 0.6 * price_idx, -5)
                    need = goods_month * it[8] / price * 1.5
                    q = max(0, round(need - g.avail(it[0])))
                    if q > 0:
                        order.append((it[0], q, rnd(it[5] * price_idx * r.uniform(0.97, 1.03)) * 100))
                if not order:
                    continue
                po_no, pol = g.purchase_order(D(day) - dt.timedelta(days=6), sup, order)
                if not ok(day):
                    continue          # ordered, goods not yet arrived
                st = 'POSTED'
                partial = in_dec26 and day >= 14
                if partial:           # first delivery of a split shipment: about 60% of each line
                    order = [(icode, max(1, round(q * 0.6)), price) for icode, q, price in order]
                gr_lines, gr_match, gr_tot = [], [], 0
                for icode, q, price in order:
                    amt = round(q * price)
                    gr_lines.append(('1-1301', amt / 100, 0, 'CC-OPS', f'{g.item[icode]["name"]} ({q} x {price/100:,.0f})',
                                     {'item': icode, 'qty': q, 'wh': 'WH-JKT'}))
                    gr_match.append((pol[icode][0], q, amt, price))
                    gr_tot += amt
                jid = g.post(D(day), 'GR', f'Penerimaan barang {po_no} dari {g.partner[sup]["name"]}',
                             gr_lines + [('2-1303', 0, gr_tot / 100, None, f'Barang diterima belum ditagih - {po_no}')],
                             ref=po_no, status=st, cp=g.partner[sup]['name'])
                g.po_match(jid, 'GR', gr_match)
                inv_day = day + 4
                if not ok(inv_day) or partial:
                    continue          # supplier invoice not yet received: stays in GRNI
                inv_lines, inv_match, dpp, var = [], [], 0, 0
                for icode, q, price in order:
                    at_po = round(q * price)
                    ip_ = price if r.random() < 0.75 else round(price * (1 + r.uniform(-0.015, 0.015)), -5)
                    at_inv = round(q * ip_)
                    inv_lines.append(('2-1303', at_po / 100, 0, None, f'{icode} {q} x {price/100:,.0f} ({po_no})'))
                    inv_match.append((pol[icode][0], q, at_inv, ip_))
                    dpp += at_inv
                    var += at_inv - at_po
                if var:
                    inv_lines.append(('5-1004', var / 100 if var > 0 else 0, -var / 100 if var < 0 else 0, 'CC-OPS', 'Selisih harga pembelian'))
                ppn = rnd(dpp / 100 * 11 / 12 * 0.12, 1)
                jid = g.post(D(inv_day), 'PJ', f'Faktur pembelian {g.partner[sup]["name"]} ({po_no})',
                             inv_lines + [('1-1401', ppn, 0), ('2-1101', 0, dpp / 100 + ppn)], partner=sup,
                             ref=f'INV-{sup}/{y}/{m:02d}/{i + 1:02d}')
                g.po_match(jid, 'INV', inv_match)
            elif kind == 'transfer':
                # restock the Surabaya warehouse for a month of branch sales
                lines = []
                for it in goods_items:
                    if not it[8]:
                        continue
                    price = round(it[5] / 0.6 * price_idx, -5)
                    want = round(goods_month * it[8] / price / 3 * 1.2)
                    q = min(int(g.avail(it[0], 'WH-JKT')), max(0, want - int(g.avail(it[0], 'WH-SBY'))))
                    if q <= 0:
                        continue
                    c = g.issue_cost(it[0], q)
                    lines += [('1-1301', 0, c / 100, None, f'Kirim ke Surabaya: {it[1]}', {'item': it[0], 'qty': q, 'wh': 'WH-JKT'}),
                              ('1-1301', c / 100, 0, None, f'Terima dari Jakarta: {it[1]}', {'item': it[0], 'qty': q, 'wh': 'WH-SBY'})]
                if lines:
                    g.post(D(day), 'IV', f'Transfer stok Gudang Jakarta ke Gudang Surabaya {m:02d}/{y}', lines, ref=f'TRF/{y}/{m:02d}')
            elif kind == 'clearance':
                q = min(int(g.avail('LPT-OLD13')), r.randint(1, 2))
                if q <= 0:
                    continue
                unit = rnd(r.uniform(7_200_000, 7_600_000))
                c = g.issue_cost('LPT-OLD13', q)
                ppn = rnd(unit * q * 11 / 12 * 0.12, 1)
                g.post(D(day), 'SJ', 'Penjualan obral laptop generasi lama ke CV Teknika Jaya', [
                    ('1-1201', unit * q + ppn, 0, 'CC-SLS', 'Tagihan termasuk PPN'),
                    ('4-1001', 0, unit * q, 'CC-SLS', f'Laptop 13" generasi lama ({q} x {unit:,.0f})', {'item': 'LPT-OLD13', 'qty': q}),
                    ('2-1201', 0, ppn, None, 'PPN Keluaran 12% x DPP 11/12'),
                    ('5-1001', c / 100, 0, 'CC-OPS', 'HPP laptop generasi lama', {'item': 'LPT-OLD13', 'qty': q}),
                    ('1-1301', 0, c / 100, 'CC-OPS', 'Pengeluaran laptop generasi lama', {'item': 'LPT-OLD13', 'qty': q})],
                    cp='CV Teknika Jaya', ref=f'INV/{y}/{m:02d}/CLR')
            elif kind == 'spare_po':
                lines, dpp = [], 0
                for it in ITEMS['ANN']:
                    if it[4] != '1-1302':
                        continue
                    q = r.randint(4, 10) if it[0] != 'SP-PSU' else r.randint(0, 2)
                    if not q:
                        continue
                    unit = rnd(it[5] * price_idx * r.uniform(0.96, 1.04))
                    lines.append(('1-1302', unit * q, 0, 'CC-OPS', it[1], {'item': it[0], 'qty': q}))
                    dpp += unit * q
                ppn = rnd(dpp * 11 / 12 * 0.12, 1)
                g.post(D(day), 'PJ', 'Pembelian suku cadang', lines + [('1-1401', ppn, 0), ('2-1101', 0, dpp + ppn)], partner='S002',
                       ref=f'PO/{y}/{m:02d}/SP')
            elif kind == 'spare_use':
                lines, tot = [], 0
                for it in ITEMS['ANN']:
                    if it[4] != '1-1302':
                        continue
                    q = min(g.avail(it[0]), r.randint(5, 13) if it[0] != 'SP-PSU' else r.randint(1, 2))
                    if q <= 0:
                        continue
                    c = g.issue_cost(it[0], q)
                    lines.append(('1-1302', 0, c / 100, None, f'Pemakaian {it[1]}', {'item': it[0], 'qty': q}))
                    tot += c
                g.post(D(day), 'IV', f'Pemakaian suku cadang untuk garansi & implementasi {m:02d}/{y}',
                       [('5-1002', tot / 100, 0, 'CC-OPS', 'Suku cadang terpakai')] + lines, ref=f'SPU/{y}/{m:02d}')
            else:
                amt = base * share
                goods_target, serv = amt * 0.85, rnd(amt * 0.15)
                cust = r.choice(customers)
                # credit control: no new credit sales to a customer above its credit limit
                cp_ = next(x for x in g.partner.values() if x['name'] == cust)
                if cp_['credit_limit'] and g.pb(cp_['code']) * 100 > cp_['credit_limit']:
                    cust = g.r2.choice([n for n in customers if n != cust and not (
                        lambda q: q['credit_limit'] and g.pb(q['code']) * 100 > q['credit_limit'])(g.partner[next(
                            k for k, v in g.partner.items() if v['name'] == n)])])
                k = r.randint(2, 4)
                picked = []
                wh_s = 'WH-SBY' if i % 3 == 2 else 'WH-JKT'
                pool = [it for it in goods_items if it[8] and (g.avail(it[0], wh_s) >= 1 or g.avail(it[0], 'WH-JKT') >= 1)]
                while pool and len(picked) < k:
                    it = r.choices(pool, weights=[x[8] for x in pool])[0]
                    picked.append(it)
                    pool.remove(it)
                wsum = sum(it[8] for it in picked) or 1
                rev_lines, cogs_lines, inv_lines, goods, hpp = [], [], [], 0, 0
                for it in picked:
                    price = round(it[5] / 0.6 * price_idx, -5)
                    unit = rnd(price * (1 - r.uniform(0, 0.06)))
                    w_ = wh_s if g.avail(it[0], wh_s) >= 1 else 'WH-JKT'
                    q = min(int(g.avail(it[0], w_)), max(1, round(goods_target * it[8] / wsum / unit)))
                    c = g.issue_cost(it[0], q)
                    rev_lines.append(('4-1001', 0, unit * q, 'CC-SLS', f'{it[1]} ({q} x {unit:,.0f})', {'item': it[0], 'qty': q}))
                    cogs_lines.append(('5-1001', c / 100, 0, 'CC-OPS', f'HPP {it[1]}', {'item': it[0], 'qty': q}))
                    inv_lines.append(('1-1301', 0, c / 100, 'CC-OPS', f'Pengeluaran {it[1]}', {'item': it[0], 'qty': q, 'wh': w_}))
                    goods += unit * q
                    hpp += c
                ppn = rnd((goods + serv) * 11 / 12 * 0.12, 1)
                br = 'SBY' if i % 3 == 2 else 'JKT'
                st = 'POSTED'
                if in_dec26 and day >= 14:
                    st = 'SUBMITTED' if i % 2 else 'DRAFT'
                jid = g.post(D(day), 'SJ', f'Faktur penjualan {cust}',
                             [('1-1201', goods + serv + ppn, 0, 'CC-SLS', 'Tagihan termasuk PPN')] + rev_lines
                             + [('4-1002', 0, serv, 'CC-SLS', 'Jasa implementasi'), ('2-1201', 0, ppn, None, 'PPN Keluaran 12% x DPP 11/12')]
                             + cogs_lines + inv_lines, branch=br, ref=f'INV/{y}/{m:02d}/{i + 1:03d}', cp=cust, status=st)
                pc_ = next(k_ for k_, v in g.partner.items() if v['name'] == cust)
                if pc_ == 'C006' and st == 'POSTED' and (y, m) >= (2026, 3) and 'C006' not in g.disputed:
                    g.disputed['C006'] = jid   # disputed by the customer: later receipts are matched to other invoices
        if ok(26):
            g.post(D(26), 'GJ', 'Beban pokok jasa implementasi (tenaga ahli subkontrak)', [
                ('5-1002', rnd(base * 0.15 * 0.46), 0, 'CC-OPS'), ('2-1301', 0, rnd(base * 0.15 * 0.46))])
            g.post(D(27), 'CD', 'Pembayaran subkontraktor implementasi', [
                ('2-1301', rnd(base * 0.15 * 0.46), 0), ('1-1102', 0, rnd(base * 0.15 * 0.46))])
        if m in (1, 7) and ok(20):
            ret = rnd(base * 0.006)
            g.post(D(20), 'SJ', 'Retur penjualan (barang cacat produksi)', [
                ('4-1101', ret, 0, 'CC-SLS'), ('2-1201', rnd(ret * 0.11, 1), 0), ('1-1201', 0, ret + rnd(ret * 0.11, 1))], cp='PT Cakra Retail Indonesia')
        # USD export service quarterly
        if m in (2, 5, 8, 11) and ok(21):
            usd = r.choice([11500, 12800, 14200])
            rate = r.choice([16150.0, 16280.0, 16420.0])
            g.post(D(21), 'SJ', f'Ekspor jasa konsultasi IT - Singapore (USD {usd:,})', [
                ('1-1104', usd * rate, 0, 'CC-SLS'), ('4-1002', 0, usd * rate, 'CC-SLS')], currency='USD', rate=rate,
                cp='Orbis Tech Pte Ltd', ref=f'EXP/{y}/{m:02d}')
        # supplier payments, one per supplier
        if ok(25):
            pay_suppliers(g, D(23), sup_codes, r.uniform(0.6, 0.7), 'Pembayaran utang pemasok')
        # payroll
        sal_s = 560_000_000 * (1.08 if y == 2026 else 1)
        sal_g = 1_080_000_000 * (1.08 if y == 2026 else 1)
        if ok(25):
            gross = sal_s + sal_g
            p21 = rnd(gross * 0.052)
            net = gross - p21
            g.post(D(24), 'BK', 'Transfer dana payroll BCA ke Mandiri', [('1-1103', net, 0), ('1-1102', 0, net)])
            g.post(D(25), 'PY', f'Gaji karyawan periode {m:02d}/{y}', [
                ('6-1001', sal_s, 0, 'CC-SLS'), ('6-2001', sal_g * 0.55, 0, 'CC-FIN'), ('6-2001', sal_g * 0.45, 0, 'CC-IT'),
                ('2-1203', 0, p21, None, 'PPh 21 (TER PP 58/2023)'), ('1-1103', 0, net)])
        # rent & insurance
        if m == 4 and ok(2):
            g.post(D(2), 'CD', f'Pembayaran sewa kantor April {y} - Maret {y + 1}', [
                ('1-1501', 1_440_000_000, 0), ('2-1205', 0, 144_000_000, None, 'PPh 4(2) 10% sewa bangunan'),
                ('1-1102', 0, 1_296_000_000)], cp='PT Graha Properti Sentosa')
        if m == 7 and ok(3):
            g.post(D(3), 'CD', f'Premi asuransi aset Juli {y} - Juni {y + 1}', [('1-1502', 126_000_000, 0), ('1-1102', 0, 126_000_000)],
                   cp='PT Asuransi Wahana Proteksi')
        if ok(28):
            amort = [('6-2002', 120_000_000, 0), ('1-1501', 0, 120_000_000)]
            ins = 10_000_000 if (y, m) < (2025, 7) else 10_500_000
            amort += [('6-2005', ins, 0), ('1-1502', 0, ins)]
            g.post(D(28), 'AJ', 'Amortisasi sewa & asuransi dibayar di muka', amort)
        # operating expenses
        if ok(8):
            u = rnd(r.uniform(68, 84) * 1_000_000)
            g.post(D(8), 'CD', 'Tagihan listrik, air & internet', [('6-2003', u, 0, 'CC-FIN'), ('1-1401', rnd(u * 0.11, 1), 0),
                                                                    ('1-1102', 0, u + rnd(u * 0.11, 1))])
        if ok(11):
            ad = rnd(r.uniform(160, 300) * 1_000_000 * season(m))
            ppn, w = rnd(ad * 0.11, 1), rnd(ad * 0.02, 1)
            g.post(D(11), 'CD', 'Jasa digital marketing & iklan', [('6-1002', ad, 0, 'CC-SLS'), ('1-1401', ppn, 0),
                                                                   ('2-1204', 0, w, None, 'PPh 23 2%'), ('1-1102', 0, ad + ppn - w)],
                   cp='PT Kreasi Media Integra')
        if ok(27):
            com, dlv = rnd(base * 0.014), rnd(base * 0.85 * 0.018)
            g.post(D(27), 'CD', 'Komisi penjualan & ongkos kirim', [('6-1003', com, 0, 'CC-SLS'), ('6-1004', dlv, 0, 'CC-OPS'),
                                                                    ('1-1102', 0, com + dlv)])
        if m % 3 == 0 and ok(20):
            pf = 82_000_000
            g.post(D(20), 'CD', 'Jasa konsultan pajak & hukum', [('6-2006', pf, 0, 'CC-FIN'), ('1-1401', rnd(pf * 0.11, 1), 0),
                                                                 ('2-1204', 0, rnd(pf * 0.02, 1)),
                                                                 ('1-1102', 0, pf + rnd(pf * 0.11, 1) - rnd(pf * 0.02, 1))],
                   cp='KJA & Konsultan Pajak Mitra')
        if ok(16):
            sup_ = rnd(r.uniform(18, 32) * 1_000_000)
            tr = rnd(r.uniform(35, 70) * 1_000_000)
            ent = rnd(r.uniform(15, 38) * 1_000_000)
            g.post(D(16), 'CD', 'Perlengkapan kantor, perjalanan dinas & jamuan', [
                ('6-2007', sup_, 0, 'CC-FIN'), ('6-2008', tr, 0, 'CC-SLS'), ('6-2009', ent, 0, 'CC-SLS', 'Tanpa daftar nominatif'),
                ('1-1102', 0, sup_ + tr + ent)])
        if (y, m) in ((2025, 3), (2026, 3)) and ok(19):
            g.post(D(19), 'CD', 'Sumbangan Ramadan & CSR', [('6-2010', 50_000_000, 0, 'CC-FIN'), ('1-1102', 0, 50_000_000)])
        if (y, m) == (2025, 8) and ok(22):
            g.post(D(22), 'TX', 'Sanksi administrasi STP PPh 23', [('8-1004', 6_500_000, 0, 'CC-FIN'), ('1-1102', 0, 6_500_000)])
        if ok(28):
            g.post(D(28), 'AJ', 'Provisi imbalan kerja (PSAK 219)', [('6-2011', 36_000_000, 0, 'CC-FIN'), ('2-2201', 0, 36_000_000)])
        if ok(5):
            g.post(D(5), 'CR', 'Penerimaan piutang lain-lain (sewa ruang gudang)', [('1-1102', 18_000_000, 0), ('7-1003', 0, 18_000_000)])
        # fixed assets
        capex = {(2025, 6): ('FA-0007', '1-2103', 650_000_000, 'Pembelian 2 unit kendaraan operasional'),
                 (2025, 9): ('FA-0008', '1-2104', 420_000_000, 'Pembelian server & laptop'),
                 (2026, 2): ('FA-0009', '1-2104', 380_000_000, 'Upgrade perangkat jaringan kantor'),
                 (2026, 8): ('FA-0010', '1-2102', 900_000_000, 'Renovasi gedung kantor Surabaya')}
        if (y, m) in capex and ok(10):
            fa, a, v, dsc = capex[(y, m)]
            ppn = rnd(v * 0.11, 1)
            jid = g.post(D(10), 'FA', f"{dsc} ({fa})", [(a, v, 0, 'CC-OPS'), ('1-1401', ppn, 0), ('1-1102', 0, v + ppn)],
                         branch='SBY' if a == '1-2102' else 'JKT', ref=fa)
            g.link_acquisition(fa, jid)
        if ok(28):
            g.depreciate(D(28))
        if (y, m) in ((2025, 12), (2026, 6)) and last <= cutoff:
            g.nrv(last)
        # financing
        if ok(26):
            intr = rnd(lt_loan * 0.095 / 12)
            stl = -g.b('2-1401')
            ints = rnd(stl * 0.1 / 12) if stl > 0 else 0
            lines = [('2-2101', 125_000_000, 0), ('8-1001', intr + ints, 0, 'CC-FIN'), ('8-1002', 2_750_000, 0, 'CC-FIN')]
            g.post(D(26), 'BK', 'Angsuran pokok & bunga pinjaman bank', lines + [('1-1102', 0, 125_000_000 + intr + ints + 2_750_000)],
                   cp='PT Bank Central Asia Tbk')
            lt_loan -= 125_000_000
        if ok(27):
            gi = rnd(g.b('1-1105') * 0.0525 / 12)
            g.post(D(27), 'BK', 'Bunga deposito (pajak final 20%)', [('1-1102', gi * 0.8, 0), ('8-1005', gi * 0.2, 0, 'CC-FIN'),
                                                                     ('7-1001', 0, gi)])
        if (y, m) == (2025, 2) and ok(27):
            g.post(D(27), 'BK', 'Pelunasan kredit modal kerja 2024 dari pencairan deposito', [('2-1401', 2_000_000_000, 0), ('1-1105', 0, 2_000_000_000)])
        if (y, m) == (2025, 3) and ok(3):
            g.post(D(3), 'BK', 'Penempatan deposito berjangka 1 bulan (ARO)', [('1-1105', 2_000_000_000, 0), ('1-1102', 0, 2_000_000_000)])
        if (y, m) == (2026, 3) and ok(9):
            g.post(D(9), 'BK', 'Pencairan kredit modal kerja', [('1-1102', 1_000_000_000, 0), ('2-1401', 0, 1_000_000_000)])
            g.post(D(16), 'GJ', 'Setoran modal tambahan pemegang saham (RUPSLB)', [
                ('1-1102', 2_500_000_000, 0), ('3-1001', 0, 2_000_000_000), ('3-2001', 0, 500_000_000)])
        if (y, m) == (2026, 9) and ok(12):
            g.post(D(12), 'BK', 'Pelunasan kredit modal kerja', [('2-1401', 1_000_000_000, 0), ('1-1102', 0, 1_000_000_000)])
        if (y, m) == (2026, 5) and ok(20):
            g.post(D(20), 'GJ', 'Pembagian dividen tunai tahun buku 2025 (RUPS Tahunan)', [('3-3001', 3_000_000_000, 0),
                                                                                           ('2-1302', 0, 3_000_000_000)])
        if (y, m) == (2026, 6) and ok(15):
            g.post(D(15), 'CD', 'Pembayaran dividen tunai', [('2-1302', 3_000_000_000, 0), ('1-1102', 0, 3_000_000_000)])
        # intercompany: IT services to subsidiary
        if ok(20):
            g.post(D(20), 'SJ', 'Jasa IT managed service ke PT Arunika Logistik Indonesia', [
                ('1-1203', 45_000_000 + 4_950_000, 0), ('4-1003', 0, 45_000_000),
                ('2-1201', 0, 4_950_000)], cp='PT Arunika Logistik Indonesia', ref=f'IC/{y}/{m:02d}')
        if m % 3 == 0 and ok(28):
            v = g.b('1-1203')
            g.post(D(28), 'CR', 'Penerimaan pelunasan piutang pihak berelasi', [('1-1102', v, 0), ('1-1203', 0, v)],
                   cp='PT Arunika Logistik Indonesia')
        # month-end revaluation of the USD bank account at the closing rate
        if last <= cutoff:
            g.revalue(last, {'USD': rates[(y, m)]})
        if m == 12 and y == 2025:
            g.post(D(30), 'AJ', 'Cadangan kerugian kredit ekspektasian (PSAK 109)', [('6-2013', 85_000_000, 0, 'CC-FIN'), ('1-1202', 0, 85_000_000)])
            g.post(D(30), 'AJ', 'Akrual bonus kinerja 2025', [('6-2001', 650_000_000, 0, 'CC-FIN'), ('2-1301', 0, 650_000_000)])
        if (y, m) == (2026, 1) and ok(22):
            g.post(D(22), 'PY', 'Pembayaran bonus kinerja 2025', [('2-1301', 650_000_000, 0), ('2-1203', 0, 32_500_000),
                                                                  ('1-1102', 0, 617_500_000)])
        # PPN month-end offset
        if ok(31) or (D(31) == last and last <= cutoff):
            out_ = -g.b('2-1201')
            in_ = g.b('1-1401')
            off = min(out_, in_)
            lines = [('2-1201', out_, 0), ('1-1401', 0, off)]
            if out_ - off > 0:
                lines.append(('2-1202', 0, out_ - off))
            g.post(last, 'TX', f'Kompensasi PPN Keluaran - Masukan masa {m:02d}/{y}', lines)
            # monthly income tax accrual (22%)
            pbt, nd, fin = g.month_pbt_fiscal((y, m))
            tax = rnd(max(0, pbt + nd - fin) * 0.22)
            if tax:
                g.post(last, 'TX', f'Akrual beban pajak kini {m:02d}/{y}', [('9-1001', tax, 0), ('2-1206', 0, tax)])
            if m == 12:
                dta = rnd((36_000_000 * 12 + 85_000_000) * 0.22)
                g.post(last, 'TX', 'Pengakuan aset pajak tangguhan (beda temporer imbalan kerja & CKPN)',
                       [('1-2301', dta, 0), ('9-1002', 0, dta)])
                p23, p25 = g.b('1-1402'), g.b('1-1403')
                g.post(last, 'TX', f'Kompensasi kredit pajak PPh 23/25 tahun {y}', [('2-1206', p23 + p25, 0), ('1-1402', 0, p23), ('1-1403', 0, p25)])
        if (m, y) == (11, 2026) or in_dec26:
            pass
        m += 1
        month_idx += 1
        if m == 13:
            y, m = y + 1, 1


def gen_sub(g):
    r = g.r
    y, m, idx = 2025, 1, 0
    cust_codes = [x[0] for x in PARTNERS['ALI'] if x[2] == 'CUSTOMER']
    clients = ['PT Sentra Retail Logistik', 'PT Agro Makmur Sejahtera', 'PT Fajar Consumer Goods', 'PT Nusa Farmasi']
    while (y, m) <= (TODAY.year, TODAY.month):
        last = dt.date(y, m, mdays(y, m))
        cutoff = TODAY if (y, m) == (TODAY.year, TODAY.month) else last

        def D(day):
            return dt.date(y, m, min(day, mdays(y, m)))

        def ok(day):
            return D(day) <= cutoff
        base = 1_150_000_000 * (1.01 ** idx) * (0.6 + 0.4 * season(m))
        if ok(10) and (y, m) != (2025, 1):
            lines = [(c, -g.b(c), 0) for c in ('2-1203', '2-1204', '2-1205') if -g.b(c) > 0]
            if lines:
                g.post(D(10), 'TX', 'Setor PPh 21/23/4(2) masa sebelumnya', lines + [('1-1102', 0, sum(l[1] for l in lines))])
        elif (y, m) == (2025, 1):
            g.post(D(10), 'TX', 'Setor PPh 21 masa Desember 2024', [('2-1203', 20_000_000, 0), ('1-1102', 0, 20_000_000)])
            g.post(D(20), 'CD', 'Pembayaran beban akrual 2024', [('2-1301', 80_000_000, 0), ('1-1102', 0, 80_000_000)])
        if ok(15) and -g.b('2-1202') > 0:
            v = -g.b('2-1202')
            g.post(D(15), 'TX', 'Setor PPN besaran tertentu', [('2-1202', v, 0), ('1-1102', 0, v)])
        if ok(17):
            rate_c = r.uniform(0.6, 0.72)
            est = sum(max(0, g.pb(c)) for c in cust_codes) * rate_c
            collect(g, D(14), cust_codes, rate_c, 'Penerimaan piutang jasa logistik', rnd(est * 0.02 / 1.011))
        for i in range(3):
            day = 6 + i * 8
            if not ok(day):
                continue
            amt = rnd(base / 3 * r.uniform(0.85, 1.15))
            ppn = rnd(amt * 0.011, 1)  # PPN besaran tertentu 1.1% (jasa pengurusan transportasi)
            cl = clients[(i + idx) % 4]
            g.post(D(day), 'SJ', f'Invoice jasa freight forwarding {cl}', [
                ('1-1201', amt + ppn, 0, 'CC-OPS'), ('4-1002', 0, amt, 'CC-OPS'), ('2-1201', 0, ppn, None, 'PPN besaran tertentu 1,1%')],
                cp=cl, status='POSTED' if not ((y, m) == (TODAY.year, TODAY.month) and day > 14) else 'SUBMITTED')
        if ok(26):
            cost = rnd(base * r.uniform(0.6, 0.66))
            g.post(D(26), 'PJ', 'Biaya angkutan & trucking vendor', [('5-1002', cost, 0, 'CC-OPS'), ('2-1101', 0, cost)],
                   partner='S001', ref=f'TRK/{y}/{m:02d}')
            pay_suppliers(g, D(27), ['S001'], 0.7, 'Pembayaran vendor trucking')
            sal = 185_000_000 * (1.07 if y == 2026 else 1)
            p21 = rnd(sal * 0.045)
            g.post(D(25), 'PY', f'Gaji karyawan {m:02d}/{y}', [('6-2001', sal, 0, 'CC-FIN'), ('2-1203', 0, p21), ('1-1102', 0, sal - p21)])
            ops = rnd(r.uniform(40, 60) * 1_000_000)
            g.post(D(26), 'CD', 'Sewa gudang, utilitas & operasional', [('6-2002', 35_000_000, 0, 'CC-OPS'), ('6-2003', ops, 0, 'CC-OPS'),
                                                                        ('2-1205', 0, 3_500_000), ('1-1102', 0, 35_000_000 + ops - 3_500_000)])
            g.depreciate(D(28))
            g.post(D(26), 'BK', 'Angsuran pinjaman investasi armada', [('2-2101', 40_000_000, 0), ('8-1001', rnd(-g.b('2-2101') * 0.1 / 12), 0),
                                                                       ('1-1102', 0, 40_000_000 + rnd(-g.b('2-2101') * 0.1 / 12))])
        if ok(9):
            lines, dpp = [], 0
            for code_, name_, unit_, _c, _a, cost_, _oq, _s, _w in ITEMS['ALI']:
                q = {'SP-BAN': r.randint(2, 6), 'SP-OLI': r.randint(60, 140), 'SP-FLT': r.randint(4, 9)}[code_]
                u = round(cost_ * (1.002 ** idx) * r.uniform(0.97, 1.03), -2)
                lines.append(('1-1302', u * q, 0, 'CC-OPS', f'{name_} ({q} {unit_})', {'item': code_, 'qty': q}))
                dpp += u * q
            ppn = rnd(dpp * 11 / 12 * 0.12, 1)
            g.post(D(9), 'CD', 'Pembelian suku cadang armada (tunai)', lines + [('1-1401', ppn, 0), ('1-1102', 0, dpp + ppn)],
                   branch='SBY', cp='Toko Sumber Teknik Surabaya', ref=f'SPB/{y}/{m:02d}')
        if ok(28):
            lines, tot = [], 0
            for code_, name_, unit_, *_x in ITEMS['ALI']:
                q = min(g.avail(code_), {'SP-BAN': r.randint(2, 6), 'SP-OLI': r.randint(60, 140), 'SP-FLT': r.randint(4, 9)}[code_])
                if q <= 0:
                    continue
                c = g.issue_cost(code_, q)
                lines.append(('1-1302', 0, c / 100, None, f'Pemakaian {name_}', {'item': code_, 'qty': q}))
                tot += c
            g.post(D(28), 'IV', f'Pemakaian suku cadang perawatan armada {m:02d}/{y}',
                   [('5-1002', tot / 100, 0, 'CC-OPS', 'Perawatan armada')] + lines, branch='SBY', ref=f'SPU/{y}/{m:02d}')
        if ok(20):
            g.post(D(20), 'PJ', 'Jasa IT managed service dari PT Arunika Niaga Nusantara', [
                ('6-2012', 45_000_000, 0, 'CC-FIN'), ('1-1401', 4_950_000, 0), ('2-1102', 0, 49_950_000)],
                cp='PT Arunika Niaga Nusantara', ref=f'IC/{y}/{m:02d}')
        if m % 3 == 0 and ok(28):
            v = -g.b('2-1102')
            g.post(D(28), 'CD', 'Pelunasan utang pihak berelasi', [('2-1102', v, 0), ('1-1102', 0, v)], cp='PT Arunika Niaga Nusantara')
        if (y, m) == (2025, 10) and ok(14):
            jid = g.post(D(14), 'FA', 'Pembelian 1 unit truk box (FA-0003)', [('1-2103', 480_000_000, 0), ('1-1401', 52_800_000, 0),
                                                                             ('1-1102', 0, 532_800_000)], branch='SBY', ref='FA-0003')
            g.link_acquisition('FA-0003', jid)
        if ok(31) or (last <= cutoff):
            out_, in_ = -g.b('2-1201'), g.b('1-1401')
            off = min(out_, in_)
            lines = [('2-1201', out_, 0), ('1-1401', 0, off)]
            if out_ - off > 0:
                lines.append(('2-1202', 0, out_ - off))
            if out_:
                g.post(last, 'TX', f'Kompensasi PPN masa {m:02d}/{y}', lines)
            pbt, nd, fin = g.month_pbt_fiscal((y, m))
            # Pasal 31E facility: revenue < 50bn -> effective ~ 50% x 22% on 4.8bn/revenue portion
            tax = rnd(max(0, pbt) * 0.22 * 0.72)
            if tax:
                g.post(last, 'TX', f'Akrual beban pajak kini {m:02d}/{y} (fasilitas Pasal 31E)', [('9-1001', tax, 0), ('2-1206', 0, tax)])
        m += 1
        idx += 1
        if m == 13:
            y, m = y + 1, 1


def seed(path=None, reset=False):
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if reset and os.path.exists(path):
        for suffix in ('', '-wal', '-shm'):
            if os.path.exists(path + suffix):
                os.remove(path + suffix)
    conn = connect(path)
    init_schema(conn)
    if conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]:
        return conn
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO fs_lines(key,statement,section,label,label_en,note_no,sort) VALUES (?,?,?,?,?,?,?)", FS_LINES)
    conn.executemany("INSERT INTO currencies(code,name,rate) VALUES (?,?,?)",
                     [('IDR', 'Rupiah Indonesia', 1), ('USD', 'US Dollar', 16350), ('SGD', 'Singapore Dollar', 12180),
                      ('EUR', 'Euro', 17650)])
    users = {}
    for un, name, role in (('admin', 'Administrator Sistem', 'admin'), ('akuntan', 'Rina Wulandari', 'accountant'),
                           ('approver', 'Budi Santoso (Finance Manager)', 'approver'), ('auditor', 'Auditor Internal', 'viewer')):
        h, s = hash_password('Demo#2026')
        users[un] = conn.execute("INSERT INTO users(username,full_name,role,password_hash,salt) VALUES (?,?,?,?,?)",
                                 (un, name, role, h, s)).lastrowid
    conn.executemany("INSERT INTO ratio_config(key,name,formula,unit,direction,healthy,attention,description,sort) VALUES (?,?,?,?,?,?,?,?,?)",
                     RATIOS)
    p = conn.execute("INSERT INTO companies(code,name,npwp,address,industry,sak_framework,entity_status) VALUES (?,?,?,?,?,?,'PARENT')",
                     ('ANN', 'PT Arunika Niaga Nusantara', '01.234.567.8-012.000', 'Jl. Jend. Sudirman Kav. 52, Jakarta Selatan',
                      'distribusi perangkat teknologi informasi dan jasa implementasi', 'SAK Indonesia (PSAK)')).lastrowid
    s = conn.execute("INSERT INTO companies(code,name,npwp,address,industry,sak_framework,parent_id,entity_status) "
                     "VALUES (?,?,?,?,?,?,?,'SUBSIDIARY_DIRECT')",
                     ('ALI', 'PT Arunika Logistik Indonesia', '02.345.678.9-013.000', 'Jl. Raya Rungkut Industri No. 8, Surabaya',
                      'jasa pengurusan transportasi (freight forwarding) dan pergudangan', 'SAK EP (Entitas Privat)', p)).lastrowid
    opening = {
        p: {'1-1101': 25e6, '1-1102': 12350e6, '1-1103': 650e6, '1-1105': 2000e6, '1-1201': 11500e6, '1-1202': 120e6,
            '1-1301': 8200e6, '1-1302': 350e6, '1-1501': 360e6, '1-1502': 60e6, '1-2101': 4000e6, '1-2102': 6000e6,
            '1-2103': 1800e6, '1-2104': 1200e6, '1-2111': 1500e6, '1-2112': 675e6, '1-2113': 600e6, '1-2201': 2000e6,
            '2-1101': 4800e6, '2-1202': 180e6, '2-1203': 95e6, '2-1204': 18e6, '2-1206': 420e6, '2-1301': 240e6,
            '2-2101': 6500e6, '2-2201': 850e6, '3-1001': 10000e6, '3-2001': 1500e6, '3-3001': 20997e6, '2-1401': 2000e6},
        s: {'1-1101': 15e6, '1-1102': 1600e6, '1-1201': 1100e6, '1-1302': 150e6, '1-2103': 2400e6, '1-2112': 600e6,
            '1-2104': 300e6, '1-2113': 150e6, '2-1101': 600e6, '2-1203': 20e6, '2-1301': 80e6, '2-2101': 1200e6,
            '3-1001': 2000e6, '3-3001': 915e6},
    }
    for cid in (p, s):
        ids = {}
        for code, name, cat, typ, parent, hdr, nb, fs, cf, fis, rel in COA:
            if cid == s and code in ('1-2201',):
                continue
            ids[code] = conn.execute(
                "INSERT INTO accounts(company_id,code,name,category,account_type,parent_id,is_header,normal_balance,fs_line,"
                "cf_line,fiscal_treatment,is_related_party,opening_balance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, code, name, cat, typ, ids.get(parent), 1 if hdr else 0, nb, fs, cf, fis, rel,
                 round(opening[cid].get(code, 0) * 100))).lastrowid
        for code, name in (('JKT', 'Kantor Pusat Jakarta'), ('SBY', 'Cabang Surabaya')):
            conn.execute("INSERT INTO branches(company_id,code,name) VALUES (?,?,?)", (cid, code, name))
        for code, name in (('CC-SLS', 'Sales & Marketing'), ('CC-OPS', 'Operations'), ('CC-FIN', 'Finance & Administration'),
                           ('CC-IT', 'Information Technology')):
            conn.execute("INSERT INTO cost_centers(company_id,code,name) VALUES (?,?,?)", (cid, code, name))
        acc = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM accounts WHERE company_id=?", (cid,))}
        taxes = [
            ('PPN-K-12', 'PPN Keluaran 12% (DPP Nilai Lain 11/12)', 'PPN_OUT', 12, 11 / 12, '2-1201', 'UU HPP; PMK 131 Tahun 2024'),
            ('PPN-K-LUX', 'PPN Keluaran 12% barang mewah (DPP = harga jual)', 'PPN_OUT', 12, 1, '2-1201', 'PMK 131 Tahun 2024'),
            ('PPN-K-BT', 'PPN Besaran Tertentu 1,1% (jasa pengurusan transportasi)', 'PPN_OUT', 1.1, 1, '2-1201', 'PMK 71 Tahun 2022'),
            ('PPN-K-0', 'PPN 0% Ekspor Jasa Kena Pajak', 'PPN_OUT', 0, 1, '2-1201', 'UU PPN Pasal 7 ayat (2)'),
            ('PPN-M-12', 'PPN Masukan 12% (DPP Nilai Lain 11/12)', 'PPN_IN', 12, 11 / 12, '1-1401', 'UU HPP; PMK 131 Tahun 2024'),
            ('PPH21-TER', 'PPh 21 karyawan tetap (TER bulanan, rata-rata)', 'PPH21', 5, 1, '2-1203', 'PP 58 Tahun 2023; PMK 168 Tahun 2023'),
            ('PPH23-2', 'PPh 23 jasa 2%', 'PPH23', 2, 1, '2-1204', 'UU PPh Pasal 23; PMK 141/2015'),
            ('PPH23-15', 'PPh 23 dividen/bunga/royalti 15%', 'PPH23', 15, 1, '2-1204', 'UU PPh Pasal 23'),
            ('PPH42-SEWA', 'PPh 4(2) sewa tanah/bangunan 10%', 'PPH4_2', 10, 1, '2-1205', 'PP 34 Tahun 2017'),
            ('PPH42-DEP', 'PPh 4(2) bunga deposito 20% (final)', 'PPH4_2', 20, 1, '8-1005', 'PP 131 Tahun 2000'),
            ('PPH25', 'Angsuran PPh Pasal 25', 'PPH25', 0, 1, '1-1403', 'UU PPh Pasal 25'),
            ('PPH-BADAN', 'PPh Badan tarif umum 22%', 'PPH_BADAN', 22, 1, '2-1206', 'UU PPh Pasal 17 ayat (1) huruf b (UU HPP)'),
        ]
        for code, name, tt, rate, dpp, a, basis in taxes:
            conn.execute("INSERT INTO tax_codes(company_id,code,name,tax_type,rate,dpp_factor,account_id,legal_basis) VALUES (?,?,?,?,?,?,?,?)",
                         (cid, code, name, tt, rate, dpp, acc.get(a), basis))
        for k, v in (('approval_required', '1'), ('segregation_of_duties', '1'), ('pph_badan_rate', '22'),
                     ('pph_badan_scheme', 'NORMAL' if cid == p else 'PASAL_31E'), ('pp55_rate', '0.5'),
                     ('po_price_tolerance_pct', '2'), ('nrv_cost_to_sell_pct', '3')):
            conn.execute("INSERT INTO settings(company_id,key,value) VALUES (?,?,?)", (cid, k, v))
        conn.execute("UPDATE accounts SET currency='USD' WHERE company_id=? AND code='1-1104'", (cid,))
        _master_subledgers(conn, cid, 'ANN' if cid == p else 'ALI', opening[cid], users['akuntan'])
    gp = Gen(conn, p, users, 2026)
    gp.company_code = 'ANN'
    gen_parent(gp)
    gp.flush_sequences()
    gs = Gen(conn, s, users, 77)
    gs.company_code = 'ALI'
    gen_sub(gs)
    gs.flush_sequences()
    conn.execute("COMMIT")
    # budgets: 2025 from actuals (+/- noise), 2026 = 2025 x growth target
    _budgets(conn, p, 1.12)
    _budgets(conn, s, 1.10)
    # closings: Jan 2025 - Dec 2025 (annual) and Jan - Oct 2026
    from ledger import close_period, annual_closing
    approver = dict(conn.execute("SELECT * FROM users WHERE username='approver'").fetchone())
    for cid in (p, s):
        conn.execute("BEGIN")
        for mth in range(1, 12):
            close_period(conn, cid, approver, 2025, mth)
        annual_closing(conn, cid, approver, 2025)
        for mth in range(1, 11):
            close_period(conn, cid, approver, 2026, mth)
        conn.execute("COMMIT")
    conn.execute("INSERT INTO audit_log(user_id, action, entity, details) VALUES (?, 'SEED', 'system', ?)",
                 (users['admin'], json.dumps({'note': 'Demo data generated'})))
    return conn


def _master_subledgers(conn, cid, ccode, opening, user_id):
    """Customers/suppliers with go-live open items, and the asset register."""
    rr = random.Random(cid * 31)
    acc = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM accounts WHERE company_id=?", (cid,))}
    cc = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM cost_centers WHERE company_id=?", (cid,))}
    br = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM branches WHERE company_id=?", (cid,))}
    for kind, acct, total_rp in (('CUSTOMER', '1-1201', opening.get('1-1201', 0)), ('SUPPLIER', '2-1101', opening.get('2-1101', 0))):
        plist = [x for x in PARTNERS[ccode] if x[2] == kind]
        total = round(total_rp * 100)
        shares = [x[5] for x in plist]
        alloc = [round(total * sh / sum(shares) / 100000) * 100000 for sh in shares]
        alloc[0] += total - sum(alloc)
        for (code, name, k, terms, limit, _sh, _f), amt in zip(plist, alloc):
            pid = conn.execute("INSERT INTO partners(company_id,code,name,kind,terms_days,credit_limit,npwp,address) "
                               "VALUES (?,?,?,?,?,?,?,?)",
                               (cid, code, name, k, terms, limit * 100, f"0{rr.randint(1, 9)}.{rr.randint(100, 999)}."
                                f"{rr.randint(100, 999)}.{rr.randint(1, 9)}-{rr.randint(100, 999)}.000",
                                rr.choice(['Jakarta Selatan', 'Jakarta Pusat', 'Tangerang', 'Surabaya', 'Bekasi', 'Bandung']))).lastrowid
            if not amt:
                continue
            sign = 1 if kind == 'CUSTOMER' else -1
            # open items from the last quarter of the legacy system: slower payers carry older items
            parts = [(dt.date(2024, 12, 18), 0.6), (dt.date(2024, 11, 22), 0.4)]
            if _f < 0.8:
                parts = [(dt.date(2024, 12, 18), 0.45), (dt.date(2024, 11, 22), 0.3), (dt.date(2024, 9, 16), 0.25)]
            left = amt
            for i, (d, w) in enumerate(parts):
                v = left if i == len(parts) - 1 else round(amt * w / 100) * 100
                left -= v
                conn.execute("INSERT INTO partner_openings(company_id,partner_id,account_id,doc_date,due_date,reference,amount) "
                             "VALUES (?,?,?,?,?,?,?)", (cid, pid, acc[acct], d.isoformat(),
                                                        (d + dt.timedelta(days=terms)).isoformat(),
                                                        f"{'INV' if sign > 0 else 'BILL'}/2024/{d.month:02d}/{code}", sign * v))
    whs = {'ANN': [('WH-JKT', 'Gudang Jakarta (Cakung)', 'JKT', 1), ('WH-SBY', 'Gudang Surabaya (Rungkut)', 'SBY', 0)],
           'ALI': [('WH-SBY', 'Gudang Armada Surabaya', 'SBY', 1)]}[ccode]
    for wc, wn, wb, wd in whs:
        conn.execute("INSERT INTO warehouses(company_id, code, name, branch_id, is_default) VALUES (?,?,?,?,?)",
                     (cid, wc, wn, br.get(wb), wd))
    # items: opening qty x unit cost; the last item of each account absorbs the rounding to the COA opening
    by_acct = {}
    for it in ITEMS[ccode]:
        by_acct.setdefault(it[4], []).append(it)
    for a_code, its in by_acct.items():
        target = round(opening.get(a_code, 0) * 100)
        vals = [it[5] * it[6] * 100 for it in its]
        vals[-1] += target - sum(vals)
        assert vals[-1] > 0
        for (code, name, unit, cat, _a, cost, oq, _sup, _w), v in zip(its, vals):
            is_goods = a_code == '1-1301'
            conn.execute(
                "INSERT INTO items(company_id,code,name,unit,category,account_id,cogs_account_id,revenue_account_id,sale_price,"
                "reorder_level,opening_qty,opening_value,tax_item_code,tax_unit_code) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, code, name, unit, cat, acc[a_code], acc['5-1001'] if is_goods else acc['5-1002'],
                 acc['4-1001'] if is_goods else None,
                 (7_500_000 if code == 'LPT-OLD13' else round(cost / 0.6, -5)) * 100 if is_goods else 0,
                 max(2, round(oq * 0.25)), oq, v, '847130' if code.startswith('LPT') else '000000',
                 {'UNIT': 'UM.0018', 'PCS': 'UM.0021', 'LTR': 'UM.0007', 'SET': 'UM.0019'}.get(unit, 'UM.0018')))
    for (code, name, a, accum, acq, cost, life, method, oacc, fg, fm, ccode_, brc) in ASSETS[ccode]:
        conn.execute(
            "INSERT INTO fixed_assets(company_id,code,name,asset_account_id,accum_account_id,expense_account_id,branch_id,"
            "cost_center_id,acquisition_date,depr_start,cost,residual,useful_life_months,method,opening_accum,fiscal_group,"
            "fiscal_method,fiscal_opening_accum,created_by,location) VALUES (?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?)",
            (cid, code, name, acc[a], acc.get(accum), acc['6-2004'] if method != 'NONE' else None, br.get(brc), cc.get(ccode_),
             acq, acq[:7], cost * 100, life, method, oacc * 100, fg, fm, oacc * 100, user_id,
             'Surabaya' if brc == 'SBY' else 'Jakarta'))


def _budgets(conn, cid, growth):
    r = random.Random(cid * 13)
    acts = conn.execute(
        "SELECT a.id, a.category, CAST(substr(j.date,6,2) AS INTEGER) m, SUM(l.debit)-SUM(l.credit) n "
        "FROM journal_lines l JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id "
        "WHERE j.company_id=? AND j.status='POSTED' AND substr(j.date,1,4)='2025' AND j.journal_type<>'CL' "
        "AND a.category IN ('REVENUE','COGS','OPEX','OTHER_INCOME','OTHER_EXPENSE','TAX_EXPENSE') GROUP BY a.id, m", (cid,)).fetchall()
    conn.execute("BEGIN")
    for a in acts:
        sign = -1 if a['category'] in ('REVENUE', 'OTHER_INCOME') else 1
        v = a['n'] * sign
        b25 = round(v * r.uniform(0.95, 1.07) / 100000) * 100000
        b26 = round(v * growth * r.uniform(0.98, 1.04) / 100000) * 100000
        conn.execute("INSERT OR REPLACE INTO budgets(company_id,account_id,year,month,amount) VALUES (?,?,?,?,?)", (cid, a['id'], 2025, a['m'], b25))
        conn.execute("INSERT OR REPLACE INTO budgets(company_id,account_id,year,month,amount) VALUES (?,?,?,?,?)", (cid, a['id'], 2026, a['m'], b26))
    conn.execute("COMMIT")


if __name__ == '__main__':
    import sys
    c = seed(reset='--reset' in sys.argv)
    print("Seeded:", c.execute("SELECT COUNT(*) FROM journals").fetchone()[0], "journals")
