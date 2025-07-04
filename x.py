import os, re

r = r'class=\\"icon icon-dl(image|video)\\">.*?<a[^>]+href=\\"([^"]+)\\"'

for f in os.listdir('.'):
    if f.endswith('.txt'):
        with open(f, 'r') as file:
            content = file.read()
            matches = re.findall(r, content)
            print(f"File: {f}, Match: {matches}") if matches else "No match found"
            file.close()
    