/**
 * SpendWise — Dashboard Interactive Visualizations (Premium Dark Fintech)
 *
 * Implements:
 *   1. Six-Month Income vs Expense Trend (Grouped Bar Chart)
 *   2. Monthly Category Expense Breakdown (Doughnut Chart)
 *
 * Architectural & Security Principles:
 *   - Parses data exclusively from <script id="dashboard-chart-data" type="application/json">.
 *   - Zero use of eval or inline JavaScript string interpolation.
 *   - Gracefully handles empty datasets and inactive months.
 *   - Formats currency tooltips according to the application's standard '$' convention.
 *   - Seamlessly integrates with the Premium Dark Fintech theme.
 */
document.addEventListener('DOMContentLoaded', function () {
    const dataElement = document.getElementById('dashboard-chart-data');
    if (!dataElement) {
        return;
    }

    let chartData;
    try {
        chartData = JSON.parse(dataElement.textContent);
    } catch (err) {
        console.error('Failed to parse dashboard chart data:', err);
        return;
    }

    if (typeof window.Chart === 'undefined') {
        console.warn('Chart.js is not loaded; dashboard charts cannot be initialized.');
        return;
    }

    /**
     * Currency formatter helper for tooltips and axes.
     */
    function formatCurrency(amount) {
        const num = Number(amount) || 0;
        return '$' + num.toLocaleString('en-US', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
    }

    // Configure global Chart.js dark defaults
    window.Chart.defaults.color = '#94a3b8'; // text-muted
    window.Chart.defaults.font.family = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif';
    window.Chart.defaults.font.size = 12;

    // -------------------------------------------------------------------------
    // 1. Income vs Expense Trend (Grouped Bar Chart)
    // -------------------------------------------------------------------------
    const trendCanvas = document.getElementById('trendChart');
    if (trendCanvas && chartData.trend) {
        const ctxTrend = trendCanvas.getContext('2d');
        new window.Chart(ctxTrend, {
            type: 'bar',
            data: {
                labels: chartData.trend.labels || [],
                datasets: [
                    {
                        label: 'Income',
                        data: chartData.trend.income || [],
                        backgroundColor: 'rgba(16, 185, 129, 0.85)', // Emerald
                        hoverBackgroundColor: '#10b981',
                        borderColor: '#10b981',
                        borderWidth: 1,
                        borderRadius: 6,
                        barPercentage: 0.65,
                        categoryPercentage: 0.55
                    },
                    {
                        label: 'Expenses',
                        data: chartData.trend.expense || [],
                        backgroundColor: 'rgba(248, 113, 113, 0.85)', // Coral red
                        hoverBackgroundColor: '#f87171',
                        borderColor: '#f87171',
                        borderWidth: 1,
                        borderRadius: 6,
                        barPercentage: 0.65,
                        categoryPercentage: 0.55
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    mode: 'index',
                    intersect: false
                },
                plugins: {
                    legend: {
                        position: 'top',
                        align: 'end',
                        labels: {
                            color: '#cbd5e1',
                            boxWidth: 10,
                            boxHeight: 10,
                            usePointStyle: true,
                            pointStyle: 'circle',
                            padding: 16,
                            font: {
                                size: 12,
                                weight: '500'
                            }
                        }
                    },
                    tooltip: {
                        backgroundColor: '#111a2e',
                        borderColor: '#1e293b',
                        borderWidth: 1,
                        titleColor: '#f8fafc',
                        titleFont: {
                            weight: '600',
                            size: 13
                        },
                        bodyColor: '#cbd5e1',
                        bodyFont: {
                            size: 12
                        },
                        padding: 12,
                        cornerRadius: 8,
                        boxPadding: 6,
                        usePointStyle: true,
                        callbacks: {
                            label: function (context) {
                                const datasetLabel = context.dataset.label || '';
                                const value = formatCurrency(context.parsed.y);
                                return ' ' + datasetLabel + ': ' + value;
                            }
                        }
                    }
                },
                scales: {
                    x: {
                        grid: {
                            display: false,
                            drawBorder: false
                        },
                        border: {
                            color: '#1e293b'
                        },
                        ticks: {
                            font: {
                                size: 12,
                                weight: '500'
                            },
                            color: '#94a3b8'
                        }
                    },
                    y: {
                        beginAtZero: true,
                        grid: {
                            color: 'rgba(255, 255, 255, 0.05)',
                            drawBorder: false
                        },
                        border: {
                            display: false
                        },
                        ticks: {
                            font: {
                                size: 11
                            },
                            color: '#94a3b8',
                            callback: function (value) {
                                return formatCurrency(value);
                            }
                        }
                    }
                }
            }
        });
    }

    // -------------------------------------------------------------------------
    // 2. Category Expense Breakdown (Doughnut Chart)
    // -------------------------------------------------------------------------
    const categoryCanvas = document.getElementById('categoryChart');
    if (categoryCanvas && chartData.has_expenses && chartData.categories && chartData.categories.labels.length > 0) {
        const ctxCategory = categoryCanvas.getContext('2d');

        // Dark theme high-contrast fintech palette (Emerald, Cyan, Violet, Amber, Rose, Blue, Teal, Indigo)
        const palette = [
            '#10b981', // Emerald
            '#06b6d4', // Cyan
            '#8b5cf6', // Violet
            '#f59e0b', // Amber
            '#f43f5e', // Rose
            '#3b82f6', // Blue
            '#14b8a6', // Teal
            '#6366f1'  // Indigo
        ];

        new window.Chart(ctxCategory, {
            type: 'doughnut',
            data: {
                labels: chartData.categories.labels,
                datasets: [
                    {
                        data: chartData.categories.amounts,
                        backgroundColor: palette.slice(0, chartData.categories.labels.length),
                        borderColor: '#111a2e', // Matches dark surface card background for seamless gaps
                        borderWidth: 2,
                        hoverOffset: 6
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '70%',
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: {
                            color: '#cbd5e1',
                            boxWidth: 10,
                            boxHeight: 10,
                            usePointStyle: true,
                            pointStyle: 'circle',
                            padding: 14,
                            font: {
                                size: 12,
                                weight: '500'
                            }
                        }
                    },
                    tooltip: {
                        backgroundColor: '#111a2e',
                        borderColor: '#1e293b',
                        borderWidth: 1,
                        titleColor: '#f8fafc',
                        titleFont: {
                            weight: '600',
                            size: 13
                        },
                        bodyColor: '#cbd5e1',
                        bodyFont: {
                            size: 12
                        },
                        padding: 12,
                        cornerRadius: 8,
                        boxPadding: 6,
                        usePointStyle: true,
                        callbacks: {
                            label: function (context) {
                                const label = context.label || '';
                                const value = formatCurrency(context.parsed);
                                const percentage = chartData.categories.percentages[context.dataIndex] || '0.0';
                                return ' ' + label + ': ' + value + ' (' + percentage + '%)';
                            }
                        }
                    }
                }
            }
        });
    }
});
