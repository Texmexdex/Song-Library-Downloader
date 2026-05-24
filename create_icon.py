"""Generate a sun icon for Tex's Auto Tune Downloader."""
from PIL import Image, ImageDraw
import math

def create_icon():
    """Create a sun icon - warm orange/yellow sun with rays on transparent bg."""
    sizes = [256, 128, 64, 48, 32, 16]
    images = []
    
    for size in sizes:
        img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        
        cx, cy = size // 2, size // 2
        scale = size / 256.0
        
        # Sun colors
        sun_outer = (255, 160, 40, 255)    # Warm orange
        sun_inner = (255, 210, 80, 255)    # Golden yellow
        sun_core = (255, 240, 150, 255)    # Bright center
        ray_color = (255, 160, 40, 230)    # Orange rays
        
        # Draw rays first (behind the sun body)
        num_rays = 12
        ray_inner_r = int(62 * scale)
        ray_outer_r = int(110 * scale)
        ray_width_angle = math.pi / 24  # Narrow rays
        
        for i in range(num_rays):
            angle = (2 * math.pi * i) / num_rays - math.pi / 2
            
            # Each ray is a narrow triangle
            tip_x = cx + int(ray_outer_r * math.cos(angle))
            tip_y = cy + int(ray_outer_r * math.sin(angle))
            
            base_x1 = cx + int(ray_inner_r * math.cos(angle - ray_width_angle))
            base_y1 = cy + int(ray_inner_r * math.sin(angle - ray_width_angle))
            base_x2 = cx + int(ray_inner_r * math.cos(angle + ray_width_angle))
            base_y2 = cy + int(ray_inner_r * math.sin(angle + ray_width_angle))
            
            draw.polygon([(tip_x, tip_y), (base_x1, base_y1), (base_x2, base_y2)],
                        fill=ray_color)
        
        # Sun body - outer circle
        sun_r = int(55 * scale)
        draw.ellipse(
            [cx - sun_r, cy - sun_r, cx + sun_r, cy + sun_r],
            fill=sun_outer
        )
        
        # Sun body - middle gradient circle
        mid_r = int(42 * scale)
        draw.ellipse(
            [cx - mid_r, cy - mid_r, cx + mid_r, cy + mid_r],
            fill=sun_inner
        )
        
        # Sun body - bright core
        core_r = int(25 * scale)
        draw.ellipse(
            [cx - core_r, cy - core_r, cx + core_r, cy + core_r],
            fill=sun_core
        )
        
        images.append(img)
    
    # Save as .ico with multiple sizes
    images[0].save(
        'app_icon.ico',
        format='ICO',
        sizes=[(s, s) for s in sizes],
        append_images=images[1:]
    )
    print(f"Created app_icon.ico with sizes: {sizes}")
    
    # Also save a PNG for reference
    images[0].save('app_icon.png', format='PNG')
    print("Created app_icon.png (256x256)")


if __name__ == '__main__':
    create_icon()
